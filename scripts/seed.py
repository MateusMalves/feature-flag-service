"""Seed demo flags: python -m scripts.seed (after alembic upgrade head)."""

from app.db import SessionLocal
from app.models import Flag, Override, Rule


def main() -> None:
    with SessionLocal() as db:
        if db.query(Flag).filter_by(key="new-checkout").first():
            print("already seeded")
            return
        flag = Flag(
            key="new-checkout",
            environment="prod",
            description="New checkout flow, gradual rollout",
            rollout_percentage=10,
        )
        flag.rules.append(
            Rule(priority=10, attribute="plan", operator="eq",
                 value="premium", result=True)
        )
        flag.overrides.append(Override(subject_id="internal-tester", value=True))
        db.add(flag)
        db.commit()
        print("seeded new-checkout (prod, 10% rollout, premium rule, 1 override)")


if __name__ == "__main__":
    main()
