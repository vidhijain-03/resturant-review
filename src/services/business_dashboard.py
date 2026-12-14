"""Read-only, tenant-scoped business reputation analytics."""
import logging
from datetime import date, timedelta
from typing import Any

from src.config.ConfigHelper import ConfigHelper
from src.infrastructure.db.MysqlHelper import MySQLHelper

logger = logging.getLogger(__name__)


class BusinessDashboard:
    def __init__(self, sql=None):
        self.sql = sql if sql is not None else MySQLHelper(logger, ConfigHelper().config)

    def _fetch(self, query, params):
        rows = self.sql.fetch_query(query, params=params)
        if rows is None:
            raise RuntimeError("Unable to retrieve dashboard data.")
        return rows

    @staticmethod
    def _identity(user: dict[str, Any]) -> tuple[int, int]:
        if not isinstance(user, dict) or user.get('role') != 'client':
            raise PermissionError('Client access required.')
        try:
            uid = int(user['user_id'])
            cid = int(user['client_id'])
            if uid <= 0 or cid <= 0:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise PermissionError('Invalid client session.') from None
        return uid, cid

    def get_dashboard_data(self, user, start_date: date, end_date: date):
        """Aggregate all matching reviews for active outlets; no review text or PII.

        End date is inclusive, with an exclusive next-day boundary in SQL.
        Dates use the database's stored review time convention.
        """
        uid, cid = self._identity(user)
        if type(start_date) is not date or type(end_date) is not date:
            raise ValueError('Select valid dates.')
        if start_date > end_date or (end_date - start_date).days > 365:
            raise ValueError('Select a date range of up to 366 days.')
        # Revalidate the logged-in account and tenant; do not trust URL filters.
        scope = self._fetch('''
            SELECT c.id AS client_id, c.company_name, c.business_type
            FROM users u JOIN clients c ON c.id = u.client_id
            WHERE u.id = %s AND c.id = %s AND u.role = 'client'
              AND u.is_active = TRUE AND c.is_active = TRUE
        ''', (uid, cid))
        if not scope:
            raise PermissionError('Client access is no longer available.')

        query = '''
            SELECT o.id AS outlet_id, o.outlet_name, o.city,
                   DATE(r.reviewed_at) AS review_date, r.platform,
                   COUNT(r.id) AS total_reviews,
                   COALESCE(SUM(r.rating), 0) AS rating_sum,
                   COUNT(CASE WHEN r.rating = 1 THEN 1 END) AS rating_1,
                   COUNT(CASE WHEN r.rating = 2 THEN 1 END) AS rating_2,
                   COUNT(CASE WHEN r.rating = 3 THEN 1 END) AS rating_3,
                   COUNT(CASE WHEN r.rating = 4 THEN 1 END) AS rating_4,
                   COUNT(CASE WHEN r.rating = 5 THEN 1 END) AS rating_5,
                   COUNT(CASE WHEN r.response_status = 'pending' THEN 1 END) AS pending,
                   COUNT(CASE WHEN r.response_status = 'draft' THEN 1 END) AS drafts,
                   COUNT(CASE WHEN r.response_status = 'responded'
                              AND NULLIF(TRIM(r.published_response), '') IS NOT NULL
                              THEN 1 END) AS responded,
                   COUNT(CASE WHEN r.response_status = 'responded'
                              AND NULLIF(TRIM(r.published_response), '') IS NOT NULL
                              AND r.responded_at >= r.reviewed_at THEN 1 END) AS timed_responses,
                   COALESCE(SUM(CASE WHEN r.response_status = 'responded'
                              AND NULLIF(TRIM(r.published_response), '') IS NOT NULL
                              AND r.responded_at >= r.reviewed_at
                              THEN TIMESTAMPDIFF(SECOND, r.reviewed_at, r.responded_at)
                              ELSE 0 END), 0) AS response_seconds
            FROM users u
            JOIN clients c ON c.id = u.client_id
            JOIN outlets o ON o.client_id = c.id AND o.is_active = TRUE
            LEFT JOIN reviews r ON r.outlet_id = o.id
                AND r.reviewed_at >= %s AND r.reviewed_at < %s
            WHERE u.id = %s AND c.id = %s AND u.role = 'client'
                AND u.is_active = TRUE AND c.is_active = TRUE
            GROUP BY o.id, o.outlet_name, o.city, DATE(r.reviewed_at), r.platform
            ORDER BY o.outlet_name, o.id, review_date, r.platform
        '''
        rows = self._fetch(query, (start_date, end_date + timedelta(days=1), uid, cid))
        return {'business': scope[0], 'rows': rows}


    def get_evidence(self, user, start_date, end_date, outlet_id=None, platform=None):
        """Return analysis fields only, with the same authorized dashboard scope."""
        uid, cid = self._identity(user)
        if type(start_date) is not date or type(end_date) is not date or start_date > end_date or (end_date - start_date).days > 365:
            raise ValueError('Select a valid date range of up to 366 days.')
        query = """
            SELECT r.id, r.topics, r.severity, r.analysis_status
            FROM users u
            JOIN clients c ON c.id = u.client_id
            JOIN outlets o ON o.client_id = c.id AND o.is_active = TRUE
            JOIN reviews r ON r.outlet_id = o.id
            WHERE u.id = %s AND c.id = %s AND u.role = 'client'
              AND u.is_active = TRUE AND c.is_active = TRUE
              AND r.reviewed_at >= %s AND r.reviewed_at < %s
        """
        params = [uid, cid, start_date, end_date + timedelta(days=1)]
        if outlet_id is not None:
            query += ' AND o.id = %s'
            params.append(outlet_id)
        if platform is not None:
            query += " AND COALESCE(NULLIF(r.platform, ''), 'Unknown') = %s"
            params.append(platform)
        return self._fetch(query + ' ORDER BY r.id', tuple(params))


COUNT_FIELDS = ('total_reviews', 'rating_sum', 'rating_1', 'rating_2', 'rating_3',
                'rating_4', 'rating_5', 'pending', 'drafts', 'responded',
                'timed_responses', 'response_seconds')


def summarize(rows):
    """Use weighted totals, not averages of outlet/day averages."""
    result = {k: sum(int(r.get(k) or 0) for r in rows) for k in COUNT_FIELDS}
    n = result['total_reviews']
    result['positive'] = result['rating_4'] + result['rating_5']
    result['neutral'] = result['rating_3']
    result['negative'] = result['rating_1'] + result['rating_2']
    result['average_rating'] = result['rating_sum'] / n if n else None
    result['positive_rate'] = 100 * result['positive'] / n if n else None
    result['response_rate'] = 100 * result['responded'] / n if n else None
    result['awaiting_response'] = n - result['responded']
    timed = result['timed_responses']
    result['average_response_hours'] = result['response_seconds'] / timed / 3600 if timed else None
    return result
