"""Initialize Reputation OS MySQL schema. Run from the project root.

This is a database bootstrap script, not a setuptools package installer.
No data is deleted, no demo accounts are created, and no Gemini calls are made.
"""
from __future__ import annotations

import argparse
import logging
import sys

logger = logging.getLogger("reputation_os.setup")
DATABASE = "reputation_os"

# Parent tables and cache reconstructed from the application's SQL queries.
# reviews matches the supplied MySQL dump (ordinary writable sentiment).
TABLES = {
    "clients": """CREATE TABLE IF NOT EXISTS clients (
        id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
        company_name VARCHAR(255) NOT NULL,
        business_type ENUM('restaurant','clinic') NOT NULL,
        is_active TINYINT(1) NOT NULL DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci""",
    "users": """CREATE TABLE IF NOT EXISTS users (
        id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
        client_id INT DEFAULT NULL,
        full_name VARCHAR(255) NOT NULL,
        email VARCHAR(255) NOT NULL,
        password_hash VARCHAR(255) NOT NULL,
        role ENUM('client','admin','operator') NOT NULL DEFAULT 'client',
        is_active TINYINT(1) NOT NULL DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        UNIQUE KEY uq_users_email (email),
        KEY idx_users_client (client_id),
        CONSTRAINT fk_users_client FOREIGN KEY (client_id) REFERENCES clients(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci""",
    "outlets": """CREATE TABLE IF NOT EXISTS outlets (
        id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
        client_id INT NOT NULL,
        outlet_name VARCHAR(255) NOT NULL,
        address VARCHAR(255) DEFAULT NULL,
        city VARCHAR(100) DEFAULT NULL,
        is_active TINYINT(1) NOT NULL DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        KEY idx_outlets_client (client_id, is_active),
        CONSTRAINT fk_outlets_client FOREIGN KEY (client_id) REFERENCES clients(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci""",
    "reviews": """CREATE TABLE IF NOT EXISTS `reviews` (
  `id` bigint NOT NULL AUTO_INCREMENT,
  `outlet_id` int NOT NULL,
  `platform` varchar(50) NOT NULL DEFAULT 'Direct',
  `external_review_id` varchar(255) DEFAULT NULL,
  `reviewer_name` varchar(255) DEFAULT NULL,
  `rating` tinyint NOT NULL,
  `review_text` text,
  `sentiment` enum('positive','neutral','negative') DEFAULT NULL,
  `response_status` enum('pending','draft','responded') DEFAULT 'pending',
  `response_draft` text,
  `published_response` text,
  `responded_by` int DEFAULT NULL,
  `reviewed_at` datetime DEFAULT CURRENT_TIMESTAMP,
  `responded_at` datetime DEFAULT NULL,
  `created_at` timestamp NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` timestamp NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  `is_public` tinyint(1) NOT NULL DEFAULT '0',
  `topics` json DEFAULT NULL,
  `severity` enum('low','medium','high','critical') DEFAULT NULL,
  `risk_flags` json DEFAULT NULL,
  `risk_score` tinyint unsigned DEFAULT NULL,
  `analysis_status` enum('pending','processing','completed','failed','skipped') NOT NULL DEFAULT 'pending',
  `analyzed_at` datetime DEFAULT NULL,
  `analysis_version` varchar(30) DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `unique_review` (`outlet_id`,`platform`,`external_review_id`),
  KEY `responded_by` (`responded_by`),
  KEY `idx_reviews_public_feed` (`outlet_id`,`is_public`,`reviewed_at`,`id`),
  KEY `idx_review_analysis` (`analysis_status`,`id`),
  CONSTRAINT `reviews_ibfk_1` FOREIGN KEY (`outlet_id`) REFERENCES `outlets` (`id`),
  CONSTRAINT `reviews_ibfk_2` FOREIGN KEY (`responded_by`) REFERENCES `users` (`id`),
  CONSTRAINT `chk_review_risk_score` CHECK ((`risk_score` between 0 and 100)),
  CONSTRAINT `reviews_chk_1` CHECK ((`rating` between 1 and 5))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci""",
    "recommendation_cache": """CREATE TABLE IF NOT EXISTS recommendation_cache (
        id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
        client_id INT NOT NULL,
        cache_key CHAR(64) NOT NULL,
        payload JSON NOT NULL,
        model_name VARCHAR(100) DEFAULT NULL,
        prompt_version VARCHAR(30) NOT NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        expires_at DATETIME NOT NULL,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        UNIQUE KEY uq_recommendation_cache (client_id, cache_key),
        KEY idx_cache_expiry (expires_at),
        CONSTRAINT fk_cache_client FOREIGN KEY (client_id) REFERENCES clients(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci""",
}

REQUIRED = {
    "clients": "id company_name business_type is_active",
    "users": "id client_id full_name email password_hash role is_active",
    "outlets": "id client_id outlet_name address city is_active",
    "reviews": "id outlet_id platform external_review_id reviewer_name rating review_text sentiment response_status response_draft published_response responded_by reviewed_at responded_at created_at updated_at is_public topics severity risk_flags risk_score analysis_status analyzed_at analysis_version",
    "recommendation_cache": "id client_id cache_key payload model_name prompt_version created_at expires_at",
}


def connection_options():
    # Reuse existing project configuration; never print credentials.
    from src.config.ConfigHelper import ConfigHelper

    config = ConfigHelper().config["database"]["mysql"]
    if config["database"] != DATABASE:
        raise ValueError("Set database.mysql.database to reputation_os. Existing app SQL uses this name explicitly.")
    return dict(host=config["host"], port=int(config.get("port", 3306)),
                user=config["username"], password=config["password"],
                connection_timeout=15, autocommit=True, charset="utf8mb4")


def validate_schema(cursor):
    """Check required columns and unique indexes; never alter existing data."""
    cursor.execute("""SELECT TABLE_NAME AS table_name, COLUMN_NAME AS column_name,
        EXTRA AS extra, DATA_TYPE AS data_type, COLUMN_TYPE AS column_type,
        COLUMN_DEFAULT AS column_default
        FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = %s""", (DATABASE,))
    metadata = {(r["table_name"], r["column_name"]): r for r in cursor.fetchall()}
    issues = []
    for table, columns in REQUIRED.items():
        missing = [c for c in columns.split() if (table, c) not in metadata]
        if missing:
            issues.append(f"{table}: missing columns: {', '.join(missing)}")
    sentiment = metadata.get(("reviews", "sentiment"))
    if sentiment and any(flag in sentiment["extra"].upper() for flag in ("STORED GENERATED", "VIRTUAL GENERATED")):
        issues.append("reviews.sentiment is generated; convert it to a writable column (see README).")
    for table, col in (("reviews", "topics"), ("reviews", "risk_flags"),
                       ("recommendation_cache", "payload")):
        row = metadata.get((table, col))
        if row and row["data_type"] != "json":
            issues.append(f"{table}.{col} must be JSON.")
    status = metadata.get(("reviews", "analysis_status"))
    if status and status["column_default"] != "pending":
        issues.append("reviews.analysis_status must default to pending.")
    if ("reviews", "ai_sentiment") in metadata:
        logger.warning("Legacy ai_sentiment exists. It is not used by the current schema; preserved for manual migration.")
    cursor.execute("""SELECT TABLE_NAME AS table_name, INDEX_NAME AS index_name,
        COLUMN_NAME AS column_name, NON_UNIQUE AS non_unique
        FROM INFORMATION_SCHEMA.STATISTICS WHERE TABLE_SCHEMA = %s
        ORDER BY TABLE_NAME, INDEX_NAME, SEQ_IN_INDEX""", (DATABASE,))
    indexes = {}
    for row in cursor.fetchall():
        if not row["non_unique"]:
            indexes.setdefault((row["table_name"], row["index_name"]), []).append(row["column_name"])
    for table, cols in (("users", ["email"]), ("reviews", ["outlet_id", "platform", "external_review_id"]),
                        ("recommendation_cache", ["client_id", "cache_key"])):
        if not any(t == table and len(c) == len(cols) and set(c) == set(cols) for (t, _), c in indexes.items()):
            issues.append(f"{table}: missing unique key ({', '.join(cols)}).")
    return issues


def setup_database(check_only=False):
    import mysql.connector

    connection = mysql.connector.connect(**connection_options())
    try:
        cursor = connection.cursor(dictionary=True)
        try:
            if not check_only:
                cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{DATABASE}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
                cursor.execute(f"USE `{DATABASE}`")
                for name, ddl in TABLES.items():
                    cursor.execute(ddl)
                    logger.info("Table ensured: %s", name)
            issues = validate_schema(cursor)
            if issues:
                for issue in issues:
                    logger.error("%s", issue)
                logger.error("Schema is not ready. Back up and apply required migrations; see README.")
                return False
            logger.info("All five required tables passed basic schema checks.")
            return True
        finally:
            cursor.close()
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check existing schema only; perform no DDL or writes.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        return 0 if setup_database(check_only=args.check) else 1
    except Exception as exc:
        # Avoid dumping passwords, connection details or customer data.
        logger.error("Setup failed: %s (MySQL error code: %s). Check config, privileges, server and existing schema.",
                     type(exc).__name__, getattr(exc, "errno", "n/a"))
        if isinstance(exc, ValueError):
            logger.error("Check database name and port configuration.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
