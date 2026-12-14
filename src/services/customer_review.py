"""Collect reviews, generate structured intelligence and persist responses."""
import json
import logging
import os
import re
from uuid import uuid4

from pydantic import ValidationError
from src.infrastructure.db.MysqlHelper import MySQLHelper
from src.config.ConfigHelper import ConfigHelper
from src.prompt.prompt import ReviewResponsePrompt
from src.services.ai_response import GeminiClient
from src.schemas.review_schema import ReviewAnalysisOutput

logger = logging.getLogger(__name__)
ANALYSIS_VERSION = "v1.0"
SENSITIVE = re.compile(
    r"[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?:\d[\s().+-]*){7,}|"
    r"\b(?:allerg\w*|hospital\w*|poison\w*|injur\w*|assault\w*|"
    r"harass\w*|discriminat\w*|lawsuit|fraud|medical|patient|"
    r"refund|password|credit card|phone number|address)\b", re.I
)


class CustomerReview:

    def __init__(self):
        self.config = ConfigHelper().config
        self.sql = MySQLHelper(logger, self.config)
        self.prompt = ReviewResponsePrompt()
        self.ai = GeminiClient(self.config)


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

    def generate_review_analysis(self, business_type, rating, review_text,
                                 company_name="", outlet_name="") -> ReviewAnalysisOutput | None:
        """One Gemini call for both reply and structured intelligence."""
        if str(business_type or "").strip().lower() != "restaurant":
            return None
        if type(rating) is not int or not 1 <= rating <= 5:
            return None
        if not isinstance(review_text, str) or SENSITIVE.search(review_text):
            return None
        try:
            prompt = self.prompt.generate_prompt(
                business_type=business_type, rating=rating, review_text=review_text,
                company_name=company_name, outlet_name=outlet_name,
            )
            raw = self.ai.generate_json(
                system=prompt["system"], user=prompt["user"],
                response_schema=ReviewAnalysisOutput, temperature=0.1,
                max_tokens=2048, timeout_ms=30000,
            )
            if raw is None:
                return None
            analysis = ReviewAnalysisOutput.model_validate(raw)
            if (SENSITIVE.search(analysis.reply)
                    or re.search(r"https?://|www\.|[<>]", analysis.reply, re.I)):
                logger.warning("Generated reply failed safety validation.")
                return None
            return analysis
        except ValidationError as exc:
            logger.warning("Review schema validation failed: %s errors", exc.error_count())
        except Exception as exc:
            logger.warning("Review analysis failed: %s", type(exc).__name__)
        return None

    @staticmethod
    def can_auto_publish(analysis: ReviewAnalysisOutput, rating: int) -> bool:
        """Initial eligibility, not a replacement for moderation."""
        return (
            os.getenv("AUTO_PUBLISH_POSITIVE", "false").strip().lower() == "true"
            and rating >= 4 and analysis.sentiment == "positive"
            and analysis.severity == "low" and analysis.risk_score <= 25
            and not analysis.risk_flags
            and not any(t.sentiment == "negative" for t in analysis.topics)
        )

    def save_review_analysis(self, outlet_id, external_review_id,
                             analysis: ReviewAnalysisOutput, auto_publish: bool) -> bool:
        """Atomically save the reply and analysis for a newly inserted review."""
        data = analysis.model_dump(mode="json")
        query = """
            UPDATE reviews
            SET
                response_draft = %s,
                published_response = %s,
                response_status = 'responded',
                sentiment = %s,
                topics = %s,
                severity = %s,
                risk_flags = %s,
                risk_score = %s,
                analysis_status = 'completed',
                analysis_version = %s,
                analyzed_at = NOW(),
                responded_at = NOW()
            WHERE outlet_id = %s
                AND platform = 'Direct'
                AND external_review_id = %s
                AND response_status = 'pending'
                AND analysis_status = 'pending'
        """

        params = (
            analysis.reply,
            analysis.reply,
            analysis.sentiment,
            json.dumps(data["topics"], ensure_ascii=False),
            analysis.severity,
            json.dumps(data["risk_flags"], ensure_ascii=False),
            analysis.risk_score,
            ANALYSIS_VERSION,
            outlet_id,
            external_review_id
        )


        return self.sql.execute_query_affected(query, params) == 1

    def update_analysis_status(self, outlet_id, external_review_id, status) -> bool:
        """Record a skipped or failed analysis without overwriting completed data."""
        if status not in {"skipped", "failed"}:
            raise ValueError("Invalid analysis status.")
        try:
            return self.sql.execute_query_affected("""
                UPDATE reviews SET analysis_status = %s
                WHERE outlet_id = %s AND platform = 'Direct'
                    AND external_review_id = %s AND analysis_status = 'pending'
            """, (status, outlet_id, external_review_id)) == 1
        except Exception as exc:
            logger.warning("Analysis status update failed: %s", type(exc).__name__)
            return False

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
        if reviewer_name is not None and not isinstance(reviewer_name, str):
            return False, "Invalid reviewer name."
        if review_text is not None and not isinstance(review_text, str):
            return False, "Invalid review text."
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

            
            affected = self.sql.execute_query_affected(
                query, params=params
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
            "analysis_status": "pending",
        }
        try:
            business_type = str(outlet.get("business_type") or "").strip().lower()
            if business_type != "restaurant" or SENSITIVE.search(review_text):
                if self.update_analysis_status(outlet_id, external_review_id, "skipped"):
                    result["analysis_status"] = "skipped"
                return True, result

            analysis = self.generate_review_analysis(
                business_type, rating, review_text,
                company_name=outlet.get("company_name") or "",
                outlet_name=outlet.get("outlet_name") or "",
            )
            if analysis is None:
                if self.update_analysis_status(outlet_id, external_review_id, "failed"):
                    result["analysis_status"] = "failed"
                return True, result

            auto_publish = self.can_auto_publish(analysis, rating)
            if not self.save_review_analysis(outlet_id, external_review_id, analysis, auto_publish):
                logger.warning("Review analysis update affected no unique row for outlet_id=%s", outlet_id)
                if self.update_analysis_status(outlet_id, external_review_id, "failed"):
                    result["analysis_status"] = "failed"
                return True, result

            result["analysis_status"] = "completed"
            result["response_status"] = "responded" if auto_publish else "draft"
            if auto_publish:
                result["reply"] = analysis.reply
        except Exception as exc:
            logger.warning("Review processing failed for outlet_id=%s: %s", outlet_id, type(exc).__name__)
            if self.update_analysis_status(outlet_id, external_review_id, "failed"):
                result["analysis_status"] = "failed"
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
        """Return tenant-scoped reviews after revalidating the authenticated user."""
        role = str(user.get("role") or "").lower()
        client_id = user.get("client_id")
        uid = user.get("user_id")
        if type(uid) is not int or uid <= 0:
            raise PermissionError("Review access is not permitted.")
        if role == "client" and client_id is not None:
            scope, params = "AND c.id = %s AND u.client_id = c.id", (uid, role, int(client_id))
        elif role in {"admin", "operator"} and client_id is None:
            scope, params = "AND u.client_id IS NULL", (uid, role)
        else:
            raise PermissionError("Review access is not permitted.")
        query = """
            SELECT r.id, r.platform, r.reviewer_name, r.rating, r.review_text,
                   r.reviewed_at, r.sentiment, r.sentiment, r.topics,
                   r.severity, r.risk_flags, r.risk_score, r.analysis_status,
                   r.analysis_version, r.analyzed_at, r.response_status,
                   r.response_draft, r.published_response, o.outlet_name, c.company_name
            FROM reviews r
            JOIN outlets o ON o.id = r.outlet_id
            JOIN clients c ON c.id = o.client_id
            JOIN users u ON u.id = %s AND u.role = %s AND u.is_active = TRUE
            WHERE o.is_active = TRUE AND c.is_active = TRUE
        """ + scope + " ORDER BY r.reviewed_at DESC, r.id DESC LIMIT 100"
        rows = self.sql.fetch_query(query, params=params)
        if rows is None:
            raise RuntimeError("Unable to retrieve reviews.")
        return rows
