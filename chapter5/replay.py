"""Branch replay from any saved turn checkpoint with remote side-effect protection."""

import argparse
import shutil
from dataclasses import dataclass
from pathlib import Path

from .checkpoint import CheckpointStore
from .ledger import DurableWorkingMemory


class RemoteSideEffectWarning(RuntimeError):
    """Raised when replaying past a step that already dispatched a remote side effect."""

    def __init__(self, effects: list[dict], from_step: int):
        self.effects = effects
        self.from_step = from_step
        names = ", ".join(f"{e['effect_id']} (step {e.get('step')})" for e in effects)
        super().__init__(
            f"Refusing to replay from step {from_step}: prior remote side effects detected [{names}]. "
            "Pass allow_remote_replay=True (or --allow-remote-replay) to acknowledge."
        )


@dataclass
class BranchContext:
    store: CheckpointStore
    parent_checkpoint: dict
    memory: DurableWorkingMemory
    prior_effects: list[dict]
    next_step: int
    prompt_override: str | None = None
    model_override: str | None = None


def prepare_branch(
    runs_root: Path,
    parent_run_id: str,
    from_step: int,
    *,
    allow_remote_replay: bool = False,
    prompt_override: str | None = None,
    model_override: str | None = None,
) -> BranchContext:
    """Fork a new child run from parent_run_id at from_step, inheriting its effect ledger."""
    parent_store = CheckpointStore(runs_root, run_id=parent_run_id)
    if from_step not in parent_store.list_turns():
        raise FileNotFoundError(f"Step {from_step} not found in run {parent_run_id}")

    prior_effects = parent_store.ledger.effects_up_to(from_step)
    if prior_effects and not allow_remote_replay:
        raise RemoteSideEffectWarning(prior_effects, from_step)

    checkpoint = parent_store.load_turn(from_step)
    branch_store = CheckpointStore(
        runs_root,
        parent_run_id=parent_run_id,
        forked_from_step=from_step,
    )
    if parent_store.ledger.path.exists():
        shutil.copy2(parent_store.ledger.path, branch_store.ledger.path)
        branch_store.ledger = type(branch_store.ledger)(branch_store.ledger.path)

    memory = DurableWorkingMemory.from_dict(checkpoint["working_memory"], branch_store.ledger)
    return BranchContext(
        store=branch_store,
        parent_checkpoint=checkpoint,
        memory=memory,
        prior_effects=prior_effects,
        next_step=from_step + 1,
        prompt_override=prompt_override,
        model_override=model_override,
    )


def main():
    parser = argparse.ArgumentParser(description="Fork a new branch run from a saved turn checkpoint.")
    parser.add_argument("--runs-root", default=str(Path(__file__).resolve().parents[1] / "outputs" / "runs"))
    parser.add_argument("--run", required=True, dest="run_id", help="Parent run_id to rewind")
    parser.add_argument("--from-step", required=True, type=int, help="Turn number to branch from")
    parser.add_argument("--prompt", dest="prompt_override", help="Optional replacement prompt/strategy label")
    parser.add_argument("--model", dest="model_override", help="Optional replacement model name")
    parser.add_argument("--allow-remote-replay", action="store_true", help="Acknowledge prior remote side effects")
    args = parser.parse_args()

    branch = prepare_branch(
        Path(args.runs_root),
        args.run_id,
        args.from_step,
        allow_remote_replay=args.allow_remote_replay,
        prompt_override=args.prompt_override,
        model_override=args.model_override,
    )
    print(
        f"Branch ready | branch_id={branch.store.run_id} | parent={args.run_id} | "
        f"from_step={args.from_step} | next_step={branch.next_step} | "
        f"prior_effects={len(branch.prior_effects)}"
    )


if __name__ == "__main__":
    main()
