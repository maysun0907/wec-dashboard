"""Distinguish the LMP1 private teams' trophy from the similarly titled drivers' trophy."""
from hashlib import sha256
import json

from alembic import op
import sqlalchemy as sa

revision = "704e18b4d2a5"
down_revision = "59d071c1efa6"
branch_labels = None
depends_on = None

# These are the observed, misparsed Drivers' Trophy signatures. The first
# three teams/points coincide with the separate Teams' Trophy in each case.
TABLES = {
    2014: ([("Rebellion Racing", 204), ("Rebellion Racing", 93), ("Lotus", 33),
            ("Lotus", 18), ("Lotus", 15)], ["12", "13", "9"]),
    2015: ([("Rebellion Racing", 134), ("Rebellion Racing", 108), ("Team ByKolles", 104),
            ("Rebellion Racing", 83), ("Rebellion Racing", 69), ("Rebellion Racing", 25)], ["12", "13", "4"]),
}


def upgrade():
    db = op.get_bind()
    for year, (signature, cars) in TABLES.items():
        rows = db.execute(sa.text("""
            SELECT st.*, t.name FROM standings_teams st
            JOIN teams t ON t.id = st.team_id JOIN seasons s ON s.id = st.season_id
            JOIN race_classes rc ON rc.id = st.race_class_id
            WHERE s.year = :year AND rc.name = 'LMP1' ORDER BY st.position
        """), {"year": year}).mappings().all()
        if ([(r["position"], r["name"], r["points"]) for r in rows] !=
                [(i, name, points) for i, (name, points) in enumerate(signature, 1)]
                or any(r["car_number"] is not None for r in rows) or len({r["after_event_id"] for r in rows}) != 1):
            continue
        # Preserve every original field (including row IDs) before correction.
        payload = json.dumps([dict(r) for r in rows], ensure_ascii=False, sort_keys=True)
        db.execute(sa.text("""
            INSERT INTO source_revisions (scope, source_url, content_hash, payload_json, collected_at)
            VALUES (:scope, :url, :digest, :payload, CURRENT_TIMESTAMP)
        """), {"scope": f"archive-team-table-repair:{year}", "payload": payload,
               "url": f"https://en.wikipedia.org/wiki/{year}_FIA_World_Endurance_Championship#FIA_Endurance_Trophy_for_Private_LMP1_Teams",
               "digest": sha256(payload.encode()).hexdigest()})
        db.execute(sa.text("UPDATE standings_teams SET car_number = :car WHERE id = :id"),
                   [{"id": r["id"], "car": car} for r, car in zip(rows, cars)])
        db.execute(sa.text("DELETE FROM standings_teams WHERE id = :id"),
                   [{"id": r["id"]} for r in rows[len(cars):]])


def downgrade():
    # The pre-repair rows remain in source_revisions. Never recreate false
    # team standings during a schema downgrade.
    pass
