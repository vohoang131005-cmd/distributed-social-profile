import json
import uuid
from faker import Faker
from db import get_connection, user_table

fake = Faker()
REGIONS = ["NA", "EU", "ASIA"]


def generate_users(n=300):
    users = []

    for i in range(n):
        region = REGIONS[i % len(REGIONS)]
        users.append({
            "oid": str(uuid.uuid4()),
            "username": fake.user_name(),
            "bio": fake.text(max_nb_chars=120),
            "region": region,
            "interests": [fake.word() for _ in range(3)]
        })

    return users


def clear_old_data(conn):
    cursor = conn.cursor()

    cursor.execute("DELETE FROM directory")
    cursor.execute("DELETE FROM users_na")
    cursor.execute("DELETE FROM users_eu")
    cursor.execute("DELETE FROM users_asia")

    conn.commit()
    cursor.close()


def insert_users(users):
    conn = get_connection()
    cursor = conn.cursor()

    clear_old_data(conn)

    counts = {region: 0 for region in REGIONS}

    for user in users:
        oid = user["oid"]
        region = user["region"]
        table = user_table(region)

        cursor.execute(
            "INSERT INTO directory (oid, region) VALUES (%s, %s)",
            (oid, region)
        )

        cursor.execute(
            f"""
            INSERT INTO {table} (oid, username, bio, region, interests)
            VALUES (%s, %s, %s, %s, CAST(%s AS JSON))
            """,
            (
                oid,
                user["username"],
                user["bio"],
                region,
                json.dumps(user["interests"], ensure_ascii=False),
            )
        )

        counts[region] += 1

    conn.commit()
    cursor.close()
    conn.close()

    print(f"Generated {len(users)} users into MySQL")
    for region in REGIONS:
        print(f"- {region}: {counts[region]} users")


if __name__ == "__main__":
    insert_users(generate_users(300))