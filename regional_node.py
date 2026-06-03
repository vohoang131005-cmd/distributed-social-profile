from flask import Flask, request, jsonify
import json
import sys
from db import get_connection, user_table, VALID_REGIONS

region = sys.argv[1].upper() if len(sys.argv) > 1 else "NA"
port = int(sys.argv[2]) if len(sys.argv) > 2 else 5001

if region not in VALID_REGIONS:
    raise ValueError(f"Invalid region: {region}. Use NA, EU, or ASIA.")

TABLE_NAME = user_table(region)
app = Flask(__name__)


def row_to_user(row):
    if not row:
        return None

    interests = row.get("interests")

    if isinstance(interests, str):
        try:
            interests = json.loads(interests)
        except json.JSONDecodeError:
            interests = []

    return {
        "oid": row["oid"],
        "username": row["username"],
        "bio": row["bio"],
        "region": row["region"],
        "interests": interests or []
    }


@app.route("/user/<oid>", methods=["GET"])
def get_user(oid):
    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute(
        f"SELECT oid, username, bio, region, interests FROM {TABLE_NAME} WHERE oid = %s",
        (oid,)
    )

    row = cursor.fetchone()

    cursor.close()
    conn.close()

    user = row_to_user(row)

    if not user:
        return jsonify({
            "error": f"User {oid} not found in {region}"
        }), 404

    return jsonify(user)


@app.route("/user", methods=["POST"])
def create_user():
    user = request.get_json(silent=True) or {}

    oid = user.get("oid")
    username = user.get("username")
    bio = user.get("bio", "")
    interests = user.get("interests", [])

    if not oid:
        return jsonify({"error": "OID is required"}), 400

    if not username:
        return jsonify({"error": "username is required"}), 400

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        f"""
        INSERT INTO {TABLE_NAME} (oid, username, bio, region, interests)
        VALUES (%s, %s, %s, %s, CAST(%s AS JSON))
        ON DUPLICATE KEY UPDATE
            username = VALUES(username),
            bio = VALUES(bio),
            region = VALUES(region),
            interests = VALUES(interests)
        """,
        (
            oid,
            username,
            bio,
            region,
            json.dumps(interests, ensure_ascii=False),
        )
    )

    conn.commit()
    cursor.close()
    conn.close()

    return jsonify({
        "status": "created",
        "oid": oid,
        "region": region
    }), 201


@app.route("/user/<oid>", methods=["DELETE"])
def delete_user(oid):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        f"DELETE FROM {TABLE_NAME} WHERE oid = %s",
        (oid,)
    )

    affected = cursor.rowcount

    conn.commit()
    cursor.close()
    conn.close()

    if affected > 0:
        return jsonify({
            "status": "deleted",
            "oid": oid,
            "region": region
        })

    return jsonify({
        "status": "not_found",
        "oid": oid,
        "region": region
    }), 404


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "alive",
        "region": region,
        "port": port,
        "storage": "mysql",
        "table": TABLE_NAME
    })


if __name__ == "__main__":
    print(f"Regional Node {region} running at http://localhost:{port}")
    print(f"Storage: MySQL table {TABLE_NAME}")

    app.run(
        host="0.0.0.0",
        port=port,
        debug=False,
        use_reloader=False
    )