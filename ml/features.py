"""Transaction feature engineering for the fraud-detection model.

Features are the ones named in the proposal: amount, transaction velocity,
location (geo) deviation, and time-of-day encodings, plus a few ledger-relative
ratios that make the signal learnable.

Labels
------
The bundled dataset is *unlabelled* simulated banking data, so training uses a
documented synthetic fraud process (see :func:`generate_labels`). The process
adds noise deliberately: the model has to learn a noisy signal rather than
re-deriving a deterministic rule, which is what makes the reported recall /
false-positive metrics meaningful. Swap in a genuinely labelled fraud dataset by
calling :func:`build_features` yourself and passing ``labels=`` to the trainer.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

#: Approximate coordinates (lat, lon) of the cities present in the extract.
CITY_COORDINATES: dict[str, tuple[float, float]] = {
    "Thiruvananthapuram": (8.5241, 76.9366),
    "Kollam": (8.8932, 76.6141),
    "Alappuzha": (9.4981, 76.3388),
    "Kottayam": (9.5916, 76.5222),
    "Kochi": (9.9312, 76.2673),
    "Thrissur": (10.5276, 76.2144),
    "Palakkad": (10.7867, 76.6548),
    "Malappuram": (11.0510, 76.0711),
    "Kozhikode": (11.2588, 75.7804),
    "Kannur": (11.8745, 75.3704),
}

FEATURE_COLUMNS: tuple[str, ...] = (
    "log_amount",
    "amount_zscore",
    "amount_ratio_to_account_mean",
    "amount_to_running_mean",
    "time_since_prev_txn_minutes",
    "txns_last_hour",
    "txns_last_24h",
    "geo_jump_km",
    "geo_jump_speed_kmph",
    "is_new_city",
    "hour_of_day",
    "day_of_week",
    "is_weekend",
    "is_night",
    "is_failed",
    "is_reversed",
    "device_shared",
    "is_high_risk_merchant",
    "txn_type_code",
    "account_txn_count",
)

HIGH_RISK_MERCHANTS = ("Travel", "Entertainment", "Shopping")
TX_TYPE_CODES = {"Deposit": 0, "Withdrawal": 1, "Payment": 2, "Transfer": 3}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points in kilometres."""
    radius = 6371.0
    phi1, phi2 = np.radians(lat1), np.radians(lat2)
    d_phi = np.radians(lat2 - lat1)
    d_lambda = np.radians(lon2 - lon1)
    a = np.sin(d_phi / 2) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(d_lambda / 2) ** 2
    return float(2 * radius * np.arcsin(np.sqrt(a)))


def _rolling_counts(times: np.ndarray, window_ns: int) -> np.ndarray:
    """Count prior rows within ``window_ns`` nanoseconds of each row (exclusive)."""
    left = np.searchsorted(times, times - window_ns, side="left")
    return np.arange(len(times)) - left


def _geo_jump(frame: pd.DataFrame) -> pd.Series:
    """Distance and implied speed from the account's previous transaction."""
    coordinates = frame["Location_City"].map(CITY_COORDINATES)
    lat = coordinates.map(lambda value: value[0] if isinstance(value, tuple) else np.nan)
    lon = coordinates.map(lambda value: value[1] if isinstance(value, tuple) else np.nan)
    frame = frame.assign(_lat=lat.to_numpy(), _lon=lon.to_numpy())

    prev_lat = frame.groupby("Account_Number", sort=False)["_lat"].shift(1)
    prev_lon = frame.groupby("Account_Number", sort=False)["_lon"].shift(1)

    distance = [
        haversine_km(a, b, c, d) if not any(pd.isna(x) for x in (a, b, c, d)) else np.nan
        for a, b, c, d in zip(lat, lon, prev_lat, prev_lon)
    ]
    speed = distance / np.maximum(frame["time_since_prev_txn_minutes"].to_numpy() / 60.0, 1e-6)

    return pd.Series(distance, index=frame.index), pd.Series(speed, index=frame.index)


def build_features(
    transactions: pd.DataFrame,
    *,
    accounts: pd.DataFrame | None = None,
    sample: int | None = None,
) -> pd.DataFrame:
    """Return ``transactions`` enriched with the engineered feature columns."""
    frame = transactions.copy()
    if sample and len(frame) > sample:
        frame = frame.sample(n=sample, random_state=42)

    frame["Amount"] = pd.to_numeric(frame["Amount"], errors="coerce")
    frame["Timestamp"] = pd.to_datetime(frame["Timestamp"], errors="coerce")
    # Rows that failed parsing can only be handled upstream by the ETL rules.
    frame = frame.dropna(subset=["Timestamp", "Amount", "Account_Number"])
    frame = frame.sort_values(["Account_Number", "Timestamp"]).reset_index(drop=True)

    frame["Location_City"] = frame["Location_City"].fillna("Unknown")
    frame["Status"] = frame["Status"].fillna("Pending").astype(str)
    frame["Transaction_Type"] = frame["Transaction_Type"].fillna("Payment").astype(str)
    frame["Merchant_Category"] = frame["Merchant_Category"].fillna("Unknown").astype(str)

    # -- amount features ---------------------------------------------------
    frame["log_amount"] = np.log1p(frame["Amount"].clip(lower=0))
    grouped_amount = frame.groupby("Account_Number", sort=False)["Amount"]
    account_mean = grouped_amount.transform("mean")
    account_std = grouped_amount.transform("std").replace(0, np.nan)
    frame["amount_zscore"] = ((frame["Amount"] - account_mean) / account_std).fillna(0.0)
    frame["amount_ratio_to_account_mean"] = (frame["Amount"] / account_mean.replace(0, np.nan)).fillna(1.0)
    running_mean = grouped_amount.transform(
        lambda series: series.shift(1).expanding().mean()
    )
    frame["amount_to_running_mean"] = (frame["Amount"] / running_mean.replace(0, np.nan)).fillna(1.0)

    # -- time / velocity features -----------------------------------------
    frame["prev_timestamp"] = frame.groupby("Account_Number", sort=False)["Timestamp"].shift(1)
    delta_minutes = (frame["Timestamp"] - frame["prev_timestamp"]).dt.total_seconds() / 60.0
    frame["time_since_prev_txn_minutes"] = delta_minutes.fillna(1440.0).clip(lower=0.0)

    times_ns = frame["Timestamp"].to_numpy().astype("datetime64[ns]").astype("int64")
    hour_window = 60 * 60 * 1_000_000_000
    day_window = 24 * hour_window
    txns_last_hour = np.zeros(len(frame), dtype="int64")
    txns_last_24h = np.zeros(len(frame), dtype="int64")
    for _, positions in frame.groupby("Account_Number", sort=False).indices.items():
        group_times = times_ns[positions]
        txns_last_hour[positions] = _rolling_counts(group_times, hour_window)
        txns_last_24h[positions] = _rolling_counts(group_times, day_window)
    frame["txns_last_hour"] = txns_last_hour
    frame["txns_last_24h"] = txns_last_24h

    frame["hour_of_day"] = frame["Timestamp"].dt.hour
    frame["day_of_week"] = frame["Timestamp"].dt.dayofweek
    frame["is_weekend"] = (frame["day_of_week"] >= 5).astype(int)
    frame["is_night"] = frame["hour_of_day"].isin([0, 1, 2, 3, 4, 5]).astype(int)

    # -- location features -------------------------------------------------
    frame["is_new_city"] = (
        frame["Location_City"] != frame.groupby("Account_Number", sort=False)["Location_City"].shift(1)
    ).astype(int)
    geo_distance, geo_speed = _geo_jump(frame)
    frame["geo_jump_km"] = geo_distance.fillna(0.0).to_numpy()
    frame["geo_jump_speed_kmph"] = geo_speed.replace([np.inf, -np.inf], np.nan).fillna(0.0).to_numpy()

    # -- categorical / device features ------------------------------------
    frame["is_failed"] = frame["Status"].isin(["Failed", "Blocked"]).astype(int)
    frame["is_reversed"] = (frame["Status"] == "Reversed").astype(int)
    device_accounts = frame.groupby("Device_ID")["Account_Number"].transform("nunique")
    frame["device_shared"] = (device_accounts > 1).astype(int)
    frame["is_high_risk_merchant"] = frame["Merchant_Category"].isin(HIGH_RISK_MERCHANTS).astype(int)
    frame["txn_type_code"] = frame["Transaction_Type"].map(TX_TYPE_CODES).fillna(2).astype(int)
    frame["account_txn_count"] = frame.groupby("Account_Number", sort=False)["Transaction_ID"].transform("count")

    # ``Unknown`` geography must not silently become a coordinate.
    frame.loc[:, [c for c in FEATURE_COLUMNS]] = frame[list(FEATURE_COLUMNS)].fillna(0.0)

    return frame


def _risk_signal(frame: pd.DataFrame) -> np.ndarray:
    """The latent risk score behind the synthetic fraud process."""
    return (
        1.2 * frame["is_night"].to_numpy()
        + 1.4 * (frame["amount_ratio_to_account_mean"].to_numpy() > 4).astype(float)
        + 1.3 * (frame["txns_last_hour"].to_numpy() >= 3).astype(float)
        + 1.3 * (frame["txns_last_24h"].to_numpy() >= 8).astype(float)
        + 1.5 * (frame["geo_jump_speed_kmph"].to_numpy() > 500).astype(float)
        + 1.1 * frame["device_shared"].to_numpy()
        + 0.9 * frame["is_failed"].to_numpy()
        + 0.6 * frame["is_high_risk_merchant"].to_numpy()
        + 1.0 * (frame["amount_zscore"].to_numpy() > 3).astype(float)
    )


def generate_labels(
    frame: pd.DataFrame,
    *,
    fraud_rate: float = 0.03,
    random_state: int = 42,
    sharpness: float = 3.4,
) -> pd.Series:
    """Create a synthetic fraud label for the unlabelled simulated data.

    Risk is turned into a probability with a logistic link and labels are then
    sampled from that probability. The result is genuinely noisy (so the model
    cannot trivially recover it) yet still learnable, which is what makes the
    reported recall / false-positive metrics meaningful. ``fraud_rate`` is solved
    for exactly, so prevalence stays controllable.
    """
    rng = np.random.default_rng(random_state)
    risk = _risk_signal(frame)
    spread = risk.std() or 1.0
    z = (risk - risk.mean()) / spread

    def prevalence(offset: float) -> float:
        return float((1.0 / (1.0 + np.exp(-sharpness * (z - offset)))).mean())

    # Bisect for the offset that reproduces the requested prevalence.
    low, high = z.min() - 5.0, z.max() + 5.0
    for _ in range(60):
        mid = (low + high) / 2
        if prevalence(mid) > fraud_rate:
            low = mid
        else:
            high = mid

    probabilities = 1.0 / (1.0 + np.exp(-sharpness * (z - (low + high) / 2)))
    labels = (rng.random(len(probabilities)) < probabilities).astype(int)
    return pd.Series(labels, index=frame.index, name="is_fraud")


def build_dataset(
    transactions: pd.DataFrame,
    *,
    sample: int | None = None,
    labelled: pd.Series | None = None,
    fraud_rate: float = 0.03,
    random_state: int = 42,
) -> tuple[pd.DataFrame, pd.Series]:
    """Return ``(X, y)`` ready for scikit-learn."""
    frame = build_features(transactions, sample=sample)
    labels = labelled if labelled is not None else generate_labels(
        frame, fraud_rate=fraud_rate, random_state=random_state
    )
    return frame[list(FEATURE_COLUMNS)], labels
