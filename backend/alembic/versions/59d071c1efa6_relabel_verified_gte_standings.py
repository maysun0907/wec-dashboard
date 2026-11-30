"""Relabel entire, source-matched GT manufacturer standings without changing points."""
from alembic import op
import sqlalchemy as sa

revision = "59d071c1efa6"
down_revision = "a2e71f4c9b30"
branch_labels = None
depends_on = None

# World Endurance GTE Manufacturers' Championship on the 2018–19,
# 2019–20 and 2021 FIA World Endurance Championship season pages.
# Exact matches only: do not relabel a new, incomplete or amended snapshot.
SNAPSHOTS = {
    2019: ("LMP1", [(1, "Porsche", 288), (2, "Ferrari", 194), (3, "Ford", 178),
                    (4, "Aston Martin", 136), (5, "BMW", 114)]),
    2020: ("LMP1", [(1, "Aston Martin", 332), (2, "Porsche", 289), (3, "Ferrari", 250)]),
    2021: ("HYPERCAR", [(1, "Ferrari", 291), (2, "Porsche", 277)]),
}


def upgrade():
    bind = op.get_bind()
    for year, (source_class, expected) in SNAPSHOTS.items():
        rows = bind.execute(sa.text("""
            SELECT sm.id, sm.after_event_id, rc.name, sm.position, m.name, sm.points
            FROM standings_manufacturers sm
            JOIN seasons s ON s.id = sm.season_id
            JOIN race_classes rc ON rc.id = sm.race_class_id
            JOIN manufacturers m ON m.id = sm.manufacturer_id
            WHERE s.year = :year AND rc.name IN (:source_class, 'GTE')
            ORDER BY sm.position
        """), {"year": year, "source_class": source_class}).all()
        if ([tuple(row[3:]) for row in rows] != expected
                or any(row[2] != source_class for row in rows)
                or len({row[1] for row in rows}) != 1):
            continue
        bind.execute(sa.text("INSERT INTO race_classes (name) VALUES ('GTE') ON CONFLICT (name) DO NOTHING"))
        query = sa.text("""
            UPDATE standings_manufacturers SET race_class_id = (SELECT id FROM race_classes WHERE name = 'GTE')
            WHERE id IN :ids
        """).bindparams(sa.bindparam("ids", expanding=True))
        bind.execute(query, {"ids": [row[0] for row in rows]})


def downgrade():
    # A schema rollback must not reinstate demonstrably incorrect sporting records.
    pass
