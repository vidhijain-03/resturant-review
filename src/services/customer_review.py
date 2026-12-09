from src.infrastructure.db.MysqlHelper import MySQLHelper
from src.config.ConfigHelper import ConfigHelper

from uuid import uuid4

import logging


logger = logging.getLogger(__name__)


class CustomerReview:

    def __init__(self):
        self.config = ConfigHelper().config
        self.sql = MySQLHelper(logger, self.config)


    def get_outlet(self, outlet_id):

        query = """
            SELECT
                o.id AS outlet_id,
                o.outlet_name,
                o.address,
                o.city,
                c.id AS client_id,
                c.company_name,
                c.business_type

            FROM outlets o

            JOIN clients c
                ON o.client_id = c.id

            WHERE o.id = %s
              AND o.is_active = TRUE
              AND c.is_active = TRUE
        """

        return self.sql.fetch_query(query)

    def submit_review(self,
        outlet_id,
        reviewer_name,
        rating,
        review_text
    ):

        if rating not in (1, 2, 3, 4, 5):
            return False, "Please select a valid rating."

        reviewer_name = (reviewer_name or "").strip()
        review_text = (review_text or "").strip()

        if len(reviewer_name) > 255:
            return False, "Name is too long."

        if len(review_text) > 2000:
            return False, "Review is too long."

        outlet = self.get_outlet(outlet_id)
        if not outlet:
            return False, "This outlet is unavailable."

        query = """
            INSERT INTO reviews
                (outlet_id, platform, external_review_id,
                reviewer_name, rating, review_text, reviewed_at)
            VALUES
                (%s, %s, %s, %s, %s, %s, NOW())
        """
        params = (
            outlet["outlet_id"],
            "Direct",
            str(uuid4()),
            reviewer_name or "Anonymous",
            rating,
            review_text or None,
        )

        try:
            affected = self.sql.execute_query(query, params)
            if not affected:
                return False, "Unable to submit review."
            return True, "Review submitted successfully."

        except Exception as e:

            logger.exception(f"Review submission failed.: {e}")

            return False, "Unable to submit review."
