
from src.infrastructure.db.MysqlHelper import MySQLHelper
from src.config.ConfigHelper import ConfigHelper
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
import logging


logger = logging.getLogger(__name__)


class Authentication:

    def __init__(self):
        self.config = ConfigHelper().config
        self.sql = MySQLHelper(logger, self.config)
        self.ph = PasswordHasher()

    def register(
        self,
        full_name,
        company_name,
        business_type,
        email,
        password,
        outlet
    ):

        email = email.strip().lower()

        try:
            existing_user = self.sql.fetch_query(f"SELECT id FROM users WHERE email = '{email}'")
            if existing_user:
                return False, "Email already registered."
            password_hash = self.ph.hash(password)
            client_query = """
                INSERT INTO clients
                (company_name, business_type)
                VALUES (%s, %s)
            """
            client_id = self.sql.execute_query_get_id(client_query,(company_name, business_type))

            # Insert user details
            user_query = """
                INSERT INTO users
                (
                    client_id,
                    full_name,
                    email,
                    password_hash,
                    role
                )
                VALUES (%s, %s, %s, %s, %s)
            """

            self.sql.execute_query_get_id(
                user_query,
                (
                    client_id,
                    full_name,
                    email,
                    password_hash,
                    "client"
                )
            )

            for _, row in outlet.iterrows():
                query = '''INSERT INTO `reputation_os`.`outlets` (`client_id`,
                    `outlet_name`,
                    `address`,
                    `city`) VALUES
                    (%s,
                    %s,
                    %s,
                    %s);'''
                self.sql.execute_query(
                    query, params=(
                        client_id,
                        row['Outlet Name'],
                        row['Address'],
                        row['City']
                    )
                )

            return True, "Registration successful."

        except Exception as e:

            logger.exception(f"Registration database error: {e}")
            return False, "Registration failed."

    def login(self, email, password):

        email = email.strip().lower()

        try:
            query = """
                SELECT
                    u.id AS user_id,
                    u.client_id,
                    u.full_name,
                    u.email,
                    u.password_hash,
                    u.role,
                    c.company_name
                FROM users u
                LEFT JOIN clients c
                    ON u.client_id = c.id
                WHERE u.email = %s
                    AND u.is_active = TRUE
                    AND (
                        u.client_id IS NULL
                        OR c.is_active = TRUE
                    )
            """
            user = self.sql.fetch_query(query, (email,))
            
            if not user:
                return False, "Invalid email or password."

            try:
                self.ph.verify(
                    user[0]["password_hash"],
                    password
                )

            except VerificationError:
                return False, "Invalid email or password."

            user[0].pop("password_hash")

            return True, user

        except Exception as e:

            logger.exception(f"Login database error: {e}")
            return False, "Unable to login."
