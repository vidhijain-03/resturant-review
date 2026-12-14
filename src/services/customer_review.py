from src.infrastructure.db.MysqlHelper import MySQLHelper
from src.config.ConfigHelper import ConfigHelper
from src.services.ai_response import AIResponse, SENSITIVE
from uuid import uuid4
import logging


logger = logging.getLogger(__name__)


class CustomerReview:

    def __init__(self):
        self.config = ConfigHelper().config
        self.sql = MySQLHelper(logger, self.config)
        self.ai = AIResponse(self.config)

    def get_active_clients(self):
        """
        Retrieve all active clients.
        """

        query = """
            SELECT
                id AS client_id,
                company_name,
                business_type
            FROM clients
            WHERE is_active = TRUE
            ORDER BY company_name
        """

        try:
            result = self.sql.fetch_query(query)
            return result or []

        except Exception:
            logger.exception("Failed to retrieve active clients.")
            raise

    def get_outlets_by_client(self, client_id):
        """
        Retrieve all active outlets for a selected client.
        """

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
            INNER JOIN clients c
                ON o.client_id = c.id
            WHERE o.client_id = %s
                AND o.is_active = TRUE
                AND c.is_active = TRUE
            ORDER BY o.outlet_name
        """

        try:
            result = self.sql.fetch_query(
                query,
                params=(client_id,)
            )

            return result or []

        except Exception:
            logger.exception(
                "Failed to retrieve outlets for client_id: %s",
                client_id
            )
            raise

    def get_outlet(self, outlet_id):
        """
        Retrieve a specific active outlet.
        Used for direct review links and QR codes.
        """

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
            INNER JOIN clients c
                ON o.client_id = c.id
            WHERE o.id = %s
                AND o.is_active = TRUE
                AND c.is_active = TRUE
        """

        try:
            result = self.sql.fetch_query(
                query,
                params=(outlet_id,)
            )

            return result[0] if result else None

        except Exception:
            logger.exception(
                "Failed to retrieve outlet_id: %s",
                outlet_id
            )
            raise

    def submit_review(
        self,
        outlet_id,
        reviewer_name,
        rating,
        review_text,
        allow_public=False
    ):
        """
        Submit a customer review without authentication.
        """

        # Validate outlet ID
        try:
            outlet_id = int(outlet_id)

            if outlet_id <= 0:
                return False, "Invalid outlet."

        except (TypeError, ValueError):
            return False, "Invalid outlet."

        # Validate rating
        if type(rating) is not int or rating not in (1, 2, 3, 4, 5):
            return False, "Please select a valid rating."

        # Clean customer inputs
        reviewer_name = (reviewer_name or "").strip()
        review_text = (review_text or "").strip()

        # Validate customer inputs
        if len(reviewer_name) > 255:
            return False, "Name is too long."

        if len(review_text) > 2000:
            return False, "Review is too long."

        query = """
            INSERT INTO reviews (
                outlet_id,
                platform,
                external_review_id,
                reviewer_name,
                rating,
                review_text,
                is_public,
                reviewed_at
            )
            SELECT
                o.id,
                %s,
                %s,
                %s,
                %s,
                %s,
                %s,
                NOW()
            FROM outlets o
            INNER JOIN clients c
                ON o.client_id = c.id
            WHERE o.id = %s
                AND o.is_active = TRUE
                AND c.is_active = TRUE
        """

        external_review_id = str(uuid4())

        try:
            outlet = self.get_outlet(outlet_id)
            if not outlet:
                return False, "This outlet is unavailable."

            is_public = (
                allow_public is True
                and str(outlet.get("business_type") or "").strip().lower() == "restaurant"
                and not SENSITIVE.search(review_text)
            )
            params = (
                "Direct", external_review_id, reviewer_name or "Anonymous",
                rating, review_text or None, int(is_public), outlet_id
            )

            
            affected = self.sql.execute_query(
                query,
                params=params
            )

            if affected == 0:
                return False, "This outlet is unavailable."

            if affected != 1:
                return False, "Unable to submit review."

            logger.info(
                "Review submitted successfully for outlet_id: %s",
                outlet_id
            )

        except Exception:
            logger.exception(
                "Review submission failed for outlet_id: %s",
                outlet_id
            )

            return False, "Unable to submit review."
        result = {
            "reviewer_name": reviewer_name or "Anonymous",
            "rating": rating,
            "review_text": review_text,
            "response_status": "pending",
            "reply": None,
            "is_public": is_public,
        }
        try:
            reply, auto_publish = self.ai.generate(
                outlet.get("business_type"), rating, review_text
            )
            if reply:
                if auto_publish:
                    update = """
                        UPDATE reviews
                        SET response_draft = %s, published_response = %s,
                            response_status = 'responded', responded_at = NOW()
                        WHERE outlet_id = %s AND platform = 'Direct'
                            AND external_review_id = %s AND response_status = 'pending'
                    """
                    args = (reply, reply, outlet_id, external_review_id)
                else:
                    update = """
                        UPDATE reviews SET response_draft = %s, response_status = 'responded', published_response = %s
                        WHERE outlet_id = %s AND platform = 'Direct'
                            AND external_review_id = %s
                    """
                    args = (reply,reply, outlet_id, external_review_id)
                self.sql.execute_query(update, args)
                result["response_status"] = "responded" if auto_publish else "draft"
                if auto_publish:
                    result["reply"] = reply
        except Exception:
            logger.warning("Response generation/storage failed for outlet_id=%s", outlet_id)

        return True, result

    def get_public_reviews(self, outlet_id):
        """Return only public restaurant reviews; never expose names or drafts."""
        if type(outlet_id) is not int or outlet_id <= 0:
            raise ValueError("Invalid outlet ID.")
        query = """
            SELECT r.id, r.rating, r.review_text, r.reviewed_at,
                    CASE WHEN r.response_status = 'responded'
                        THEN r.published_response ELSE NULL END AS published_response
            FROM reviews r
            JOIN outlets o ON o.id = r.outlet_id
            JOIN clients c ON c.id = o.client_id
            WHERE r.outlet_id = %s
                AND r.is_public = TRUE AND r.platform = 'Direct'
                AND o.is_active = TRUE AND c.is_active = TRUE
                AND LOWER(TRIM(c.business_type)) = 'restaurant'
            ORDER BY r.reviewed_at DESC, r.id DESC
            LIMIT 50
        """
        rows = self.sql.fetch_query(query, params=(outlet_id,))
        if rows is None:
            raise RuntimeError("Unable to retrieve public reviews.")
        return rows

    def get_reviews(self, user):
        """Return tenant-scoped reviews. Global access is explicitly role-gated."""
        role = str(user.get("role") or "").lower()
        client_id = user.get("client_id")
        if role == "client" and client_id is not None:
            scope, params = "AND c.id = %s", (int(client_id),)
        elif role in {"admin", "operator"} and client_id is None:
            scope, params = "", ()
        else:
            raise PermissionError("Review access is not permitted.")
        query = """
            SELECT r.id, r.platform, r.reviewer_name, r.rating, r.review_text,
                    r.reviewed_at, r.response_status, r.response_draft,
                    r.published_response, o.outlet_name, c.company_name
            FROM reviews r
            JOIN outlets o ON o.id = r.outlet_id
            JOIN clients c ON c.id = o.client_id
            WHERE o.is_active = TRUE AND c.is_active = TRUE
        """ + scope + " ORDER BY r.reviewed_at DESC, r.id DESC LIMIT 100"
        rows = self.sql.fetch_query(query, params=params)
        if rows is None:
            raise RuntimeError("Unable to retrieve reviews.")
        return rows
