"""Deterministic, read-only recommendations from tenant-scoped aggregates."""
from typing import Any


class RecommendationService:
    MIN_OUTLET_REVIEWS = 5
    MIN_BUSINESS_REVIEWS = 10
    MIN_TIMED_RESPONSES = 5

    @classmethod
    def generate(cls, metrics: dict[str, Any], outlets: list[dict[str, Any]],
                 *, business_type: str = '', all_platforms: bool = True) -> list[dict[str, str]]:
        actions = []

        def add(priority, owner, title, reason, action, timeline, target):
            actions.append(dict(priority=priority, owner=owner, title=title,
                                reason=reason, action=action, timeline=timeline, target=target))

        n = int(metrics['total_reviews'])
        rating = metrics['average_rating']
        response_rate = metrics['response_rate']
        hours = metrics['average_response_hours']
        eligible = [o for o in outlets if o['Reviews'] >= cls.MIN_OUTLET_REVIEWS
                    and o['Average rating'] is not None]
        if n >= cls.MIN_BUSINESS_REVIEWS and rating is not None and rating < 3.5:
            add('High', 'Business owner', 'Improve overall customer satisfaction',
                f'Average rating is {rating:.1f}/5 across {n} reviews.',
                'Discuss the feedback with outlet managers and agree on measurable service improvements.',
                '7 days', 'Reach an average rating of at least 4.0/5 over a comparable period.')
        if n >= cls.MIN_BUSINESS_REVIEWS and metrics['negative'] / n > .20:
            add('High', 'Business owner', 'Investigate low-rating feedback',
                f"{metrics['negative']} of {n} reviews ({metrics['negative']/n:.0%}) are rated 1–2 stars.",
                'Ask the operations team for a summary of recurring concerns and review the underlying service processes.',
                '7 days', 'Reduce the low-rating share to 20% or less over a comparable period.')
        if n and response_rate is not None and response_rate < 80:
            add('High' if response_rate < 50 else 'Medium', 'Reputation OS team',
                'Prioritize unanswered reviews',
                f"Response rate is {response_rate:.1f}%; {metrics['awaiting_response']} reviews lack a published reply.",
                'Review the unanswered queue, prioritize complaints and approve appropriate replies. Use private channels for sensitive feedback.',
                '48 hours', 'Target 95% response coverage where replies are appropriate.')
        if metrics['timed_responses'] >= cls.MIN_TIMED_RESPONSES and hours is not None and hours > 24:
            add('Medium', 'Reputation OS team', 'Reduce response turnaround time',
                f"Average response time is {hours:.1f} hours for {metrics['timed_responses']} timed replies.",
                'Review response queues, approval bottlenecks and team coverage.', '7 days',
                'Target an average response time of 24 hours or less.')
        if eligible:
            worst = min(eligible, key=lambda o: o['Average rating'])
            best = max(eligible, key=lambda o: o['Average rating'])
            if worst['Average rating'] < 3.5:
                add('High', 'Business owner', f"Review performance: {worst['Outlet']}",
                    f"Average rating is {worst['Average rating']:.1f}/5 from {worst['Reviews']} reviews.",
                    'Meet the outlet manager and investigate the specific concerns with the operations team.',
                    '7 days', 'Reach at least 4.0/5 over a comparable period.')
            if len(eligible) >= 2 and best['Average rating'] - worst['Average rating'] >= 1.0:
                add('Medium', 'Business owner', 'Reduce the outlet performance gap',
                    f"{best['Outlet']} ({best['Average rating']:.1f}/5) and {worst['Outlet']} ({worst['Average rating']:.1f}/5) differ by at least one star.",
                    'Compare outlet processes and test transferable practices from the higher-rated outlet.',
                    '30 days', 'Reduce the rating gap to less than one star over a comparable period.')
        if all_platforms:
            empty = [o['Outlet'] for o in outlets if not o['Reviews']]
            if empty:
                action = ('Provide a private, voluntary feedback channel to all visitors.' if business_type.strip().lower() == 'clinic'
                          else 'Make outlet-specific feedback QR codes available to all customers without incentives or selective solicitation.')
                names = ', '.join(empty[:3]) + (f' and {len(empty)-3} more' if len(empty) > 3 else '')
                add('Opportunity', 'Business owner', 'Increase feedback coverage',
                    f'{len(empty)} outlet(s) have no reviews in the selected period: {names}.', action,
                    '30 days', 'Collect voluntary feedback at each outlet.')
        if n >= cls.MIN_BUSINESS_REVIEWS and rating is not None and rating >= 4.5:
            add('Opportunity', 'Business owner', 'Maintain strong customer satisfaction',
                f'Average rating is {rating:.1f}/5 across {n} reviews.',
                'Identify practices customers appreciate and continue monitoring feedback.', '30 days',
                'Maintain an average rating of at least 4.5/5.')
        if 0 < n < cls.MIN_BUSINESS_REVIEWS:
            add('Opportunity', 'Business owner', 'Collect more feedback before drawing conclusions',
                f'Only {n} reviews match the selected filters.', 'Encourage voluntary feedback from all customers.',
                '30 days', f'Collect at least {cls.MIN_BUSINESS_REVIEWS} reviews for a more informative snapshot.')
        if not actions and n:
            add('Opportunity', 'Business owner', 'Continue monitoring customer feedback',
                'No configured recommendation threshold was triggered.',
                'Review the metrics regularly and discuss new concerns with the operations team.',
                '30 days', 'Maintain or improve current performance.')
        order = {'High': 0, 'Medium': 1, 'Opportunity': 2}
        return sorted(actions, key=lambda a: order[a['priority']])
