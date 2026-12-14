from typing import Literal
from pydantic import BaseModel, Field, model_validator


Sentiment = Literal[
    "positive",
    "neutral",
    "negative"
]

Severity = Literal[
    "low",
    "medium",
    "high",
    "critical"
]

TopicName = Literal[
    # Common topics
    "waiting_time",
    "service",
    "staff_behaviour",
    "hygiene",
    "cleanliness",
    "pricing",
    "accessibility",
    "communication",
    "availability",
    "facilities",
    "parking",

    # Restaurant-specific topics
    "food_quality",
    "food_temperature",
    "ambience",
    "order_accuracy",

    # Clinic-specific topics
    "appointment_booking",
    "billing",
    "administrative_experience",

    "other"
]

RiskFlag = Literal[
    "food_safety",
    "hygiene_concern",
    "legal_threat",
    "staff_misconduct",
    "discrimination",
    "harassment",
    "privacy_violation",
    "personal_information_request",
    "refund_request",
    "patient_safety",
    "prompt_injection",
    "reputational_risk",
    "physical_threat",
    "inappropriate_content"
]


class ReviewTopic(BaseModel):

    topic: TopicName = Field(
        description="Specific business aspect mentioned in the review."
    )

    sentiment: Sentiment = Field(
        description="Customer sentiment towards this specific topic."
    )


class ReviewAnalysisOutput(BaseModel):

    reply: str = Field(
        description=(
            "Professional, privacy-safe customer-facing "
            "response addressing the actual feedback."
        )
    )

    sentiment: Sentiment = Field(
        description=(
            "Overall sentiment based on the review text "
            "and rating, prioritizing explicit feedback."
        )
    )

    topics: list[ReviewTopic] = Field(
        description=(
            "Unique business topics mentioned in the review, "
            "along with their individual sentiment."
        )
    )

    severity: Severity = Field(
        description="Urgency and seriousness of the reported concern."
    )

    risk_flags: list[RiskFlag] = Field(
        description=(
            "Potential risks identified in the review. "
            "Return an empty list when no risk is identified."
        )
    )

    risk_score: int = Field(
        ge=0,
        le=100,
        strict=True,
        description="Estimated risk score between 0 and 100."
    )

    @model_validator(mode="after")
    def validate_analysis(self):

        self.reply = self.reply.strip()

        if not self.reply:
            raise ValueError("Reply cannot be empty.")

        severity_ranges = {
            "low": (0, 25),
            "medium": (26, 50),
            "high": (51, 75),
            "critical": (76, 100)
        }

        minimum, maximum = severity_ranges[self.severity]

        if not minimum <= self.risk_score <= maximum:
            raise ValueError(
                "Risk score is inconsistent with severity."
            )

        # Remove duplicate topics with the same sentiment.
        unique_topics = {}

        for item in self.topics:
            key = (item.topic, item.sentiment)
            unique_topics[key] = item

        self.topics = list(unique_topics.values())

        # Remove duplicate risk flags.
        self.risk_flags = list(
            dict.fromkeys(self.risk_flags)
        )

        return self
