import os
import mysql.connector

MYSQL_CONFIG = {
    "host": os.getenv("MYSQL_HOST", "127.0.0.1"),
    "port": int(os.getenv("MYSQL_PORT", "3306")),
    "user": os.getenv("MYSQL_USER", "root"),
    "password": os.getenv("MYSQL_PASSWORD", "123456"),
    "database": os.getenv("MYSQL_DATABASE", "distributed_social_profile"),
}

VALID_REGIONS = {"NA", "EU", "ASIA"}


def get_connection():
    return mysql.connector.connect(**MYSQL_CONFIG)


def user_table(region):
    region = region.upper()
    if region not in VALID_REGIONS:
        raise ValueError(f"Invalid region: {region}. Use NA, EU, or ASIA.")

    return {
        "NA": "users_na",
        "EU": "users_eu",
        "ASIA": "users_asia",
    }[region]