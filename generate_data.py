import json
import os
import uuid
from faker import Faker

fake = Faker()
REGIONS = ["NA", "EU", "ASIA"]
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")


def generate_users(n=300):
    """Generate sample User objects with immutable OID and region state."""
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


def save_fragments(users):
    """Horizontally fragment users by region and create a global OID directory."""
    os.makedirs(DATA_DIR, exist_ok=True)
    fragments = {region: {} for region in REGIONS}
    directory = {}

    for user in users:
        oid = user["oid"]
        region = user["region"]
        if region not in fragments:
            raise ValueError(f"Unknown region: {region}")

        # Keep region inside the object state to match the project schema.
        fragments[region][oid] = user
        directory[oid] = region

    for region, fragment in fragments.items():
        with open(os.path.join(DATA_DIR, f"node_{region}.json"), "w", encoding="utf-8") as f:
            json.dump(fragment, f, indent=2, ensure_ascii=False)

    with open(os.path.join(DATA_DIR, "directory.json"), "w", encoding="utf-8") as f:
        json.dump(directory, f, indent=2, ensure_ascii=False)

    print(f"Generated {len(users)} users")
    for region in REGIONS:
        print(f"- {region}: {len(fragments[region])} users")
    print(f"Data files created in {DATA_DIR}")


if __name__ == "__main__":
    save_fragments(generate_users(300))
