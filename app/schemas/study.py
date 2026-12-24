"""Prespecified publication-year reconstruction protocol."""

from pydantic import Field, model_serializer, model_validator

from app.schemas.analytics import Contract


class StudyProtocol(Contract):
    start_year: int = Field(default=2000, ge=1900, le=2100, strict=True)
    topic_fit_end: int = Field(default=2015, ge=1900, le=2100, strict=True)
    validation_end: int = Field(default=2018, ge=1900, le=2100, strict=True)
    test_end: int = Field(default=2021, ge=1900, le=2100, strict=True)
    # Topic-fit window length. Nine years keeps the original 2000-2015 design;
    # shorter catalogues (e.g. 2019-2024) may declare fewer. Four is the floor:
    # three annual lags plus one observed target inside the fit window.
    min_topic_fit_years: int = Field(default=9, ge=4, le=50, strict=True)
    topic_candidates: list[int] = Field(
        default_factory=lambda: [6, 8, 10], min_length=1, max_length=5
    )
    ridge_alphas: list[float] = Field(
        default_factory=lambda: [0.1, 1.0, 10.0, 100.0], min_length=1, max_length=8
    )
    max_features: int = Field(default=5000, ge=100, le=10000, strict=True)
    min_df: int = Field(default=3, ge=1, le=100, strict=True)
    seed: int = Field(default=42, ge=0, le=2**32 - 1, strict=True)
    approval_reference: str = Field(min_length=5, max_length=2000)
    rationale: str = Field(min_length=20, max_length=4000)

    @model_validator(mode="after")
    def chronological(self):
        if not (
            self.start_year + self.min_topic_fit_years - 1
            <= self.topic_fit_end
            < self.validation_end
            < self.test_end
            and self.test_end - self.start_year <= 100
        ):
            raise ValueError("Ordered, bounded train/validation/test years required")
        if (
            len(set(self.topic_candidates)) != len(self.topic_candidates)
            or any(
                type(k) is not int or not 2 <= k <= 30 for k in self.topic_candidates
            )
            or any(not 0 < a <= 100000 for a in self.ridge_alphas)
            or len(set(self.ridge_alphas)) != len(self.ridge_alphas)
        ):
            raise ValueError("Unique bounded candidate parameters required")
        return self

    @model_serializer(mode="wrap")
    def _keep_default_identity(self, handler):
        # Omit the default so protocols written before this field keep the same
        # dump, and therefore the same run fingerprints, as before.
        data = handler(self)
        if data.get("min_topic_fit_years") == 9:
            del data["min_topic_fit_years"]
        return data
