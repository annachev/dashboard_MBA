"""
Metric calculations and interpolation logic for the Philips Threshold Dashboard.

This module handles:
- Linear interpolation for non-standard threshold values
- Stakeholder score calculations
- Metric retrieval and caching
"""

from typing import Dict, Any, Tuple, Optional
import numpy as np
import streamlit as st

from data.exhibits import (
    THRESHOLDS,
    GEOGRAPHIC_FAIRNESS,
    STANDARD_THRESHOLDS,
    TOTAL_SUPPLIERS
)


def is_standard_threshold(threshold: float) -> bool:
    """
    Check if a threshold value is in the standard set with actual model output.

    Args:
        threshold: The threshold value to check

    Returns:
        True if threshold is a standard value, False otherwise
    """
    return threshold in STANDARD_THRESHOLDS


def get_neighboring_thresholds(threshold: float) -> Tuple[float, float]:
    """
    Find the two standard thresholds that bracket the given threshold.

    Args:
        threshold: The threshold value to find neighbors for

    Returns:
        Tuple of (lower_threshold, upper_threshold)
    """
    sorted_thresholds = sorted(STANDARD_THRESHOLDS)

    # Handle edge cases
    if threshold <= sorted_thresholds[0]:
        return sorted_thresholds[0], sorted_thresholds[1]
    if threshold >= sorted_thresholds[-1]:
        return sorted_thresholds[-2], sorted_thresholds[-1]

    # Find bracketing thresholds
    for i in range(len(sorted_thresholds) - 1):
        if sorted_thresholds[i] <= threshold <= sorted_thresholds[i + 1]:
            return sorted_thresholds[i], sorted_thresholds[i + 1]

    # Fallback (shouldn't reach here)
    return sorted_thresholds[0], sorted_thresholds[-1]


def interpolate_value(
    threshold: float,
    lower_thresh: float,
    upper_thresh: float,
    lower_val: float,
    upper_val: float
) -> float:
    """
    Perform linear interpolation between two values.

    Args:
        threshold: The target threshold
        lower_thresh: The lower bounding threshold
        upper_thresh: The upper bounding threshold
        lower_val: The value at the lower threshold
        upper_val: The value at the upper threshold

    Returns:
        Interpolated value at the target threshold
    """
    if upper_thresh == lower_thresh:
        return lower_val

    ratio = (threshold - lower_thresh) / (upper_thresh - lower_thresh)
    return lower_val + ratio * (upper_val - lower_val)


@st.cache_data
def get_metrics_for_threshold(threshold: float) -> Dict[str, Any]:
    """
    Get all metrics for a given threshold, using interpolation if needed.

    Args:
        threshold: The threshold value (0.45 to 0.75)

    Returns:
        Dictionary with all metrics for the threshold
    """
    # If it's a standard threshold, return exact values
    if is_standard_threshold(threshold):
        return THRESHOLDS[threshold].copy()

    # Otherwise, interpolate
    lower_thresh, upper_thresh = get_neighboring_thresholds(threshold)
    lower_metrics = THRESHOLDS[lower_thresh]
    upper_metrics = THRESHOLDS[upper_thresh]

    interpolated = {}
    for key in lower_metrics:
        interpolated[key] = interpolate_value(
            threshold,
            lower_thresh,
            upper_thresh,
            lower_metrics[key],
            upper_metrics[key]
        )
        # Round certain metrics to integers
        if key in ["flagged", "false_positives", "false_negatives"]:
            interpolated[key] = int(round(interpolated[key]))

    return interpolated


def get_geographic_rates_for_threshold(threshold: float) -> Dict[str, float]:
    """
    Get geographic flagging rates for a given threshold.
    Uses interpolation for non-standard thresholds.

    Args:
        threshold: The threshold value

    Returns:
        Dictionary mapping region to flagging rate
    """
    geo_thresholds = [0.50, 0.60, 0.70]

    # If exact match, return directly
    if threshold in geo_thresholds:
        return {region: rates[threshold] for region, rates in GEOGRAPHIC_FAIRNESS.items()}

    # Find neighboring thresholds
    if threshold < 0.50:
        lower_thresh, upper_thresh = 0.50, 0.60
    elif threshold > 0.70:
        lower_thresh, upper_thresh = 0.60, 0.70
    elif threshold < 0.60:
        lower_thresh, upper_thresh = 0.50, 0.60
    else:
        lower_thresh, upper_thresh = 0.60, 0.70

    result = {}
    for region, rates in GEOGRAPHIC_FAIRNESS.items():
        result[region] = interpolate_value(
            threshold,
            lower_thresh,
            upper_thresh,
            rates[lower_thresh],
            rates[upper_thresh]
        )

    return result


def calculate_geographic_disparity(threshold: float) -> float:
    """
    Calculate the maximum disparity in flagging rates across regions.

    Args:
        threshold: The threshold value

    Returns:
        The difference between max and min regional flagging rates
    """
    rates = get_geographic_rates_for_threshold(threshold)
    return max(rates.values()) - min(rates.values())


@st.cache_data
def calculate_stakeholder_scores(threshold: float) -> Dict[str, float]:
    """
    Calculate stakeholder alignment scores for a given threshold.

    Scoring formulas:
    - CFO: 10 * (1 - cost/8.0) - lower cost = higher score
    - CSO: 10 * (1 - false_negatives/250) - fewer FN = higher score
    - Relations: 10 * (1 - flagged/1000) - fewer flagged = higher score
    - Fairness: 10 * (1 - disparity/30) - lower disparity = higher score

    Args:
        threshold: The threshold value

    Returns:
        Dictionary with scores for each stakeholder perspective
    """
    metrics = get_metrics_for_threshold(threshold)
    disparity = calculate_geographic_disparity(threshold)

    # Calculate individual scores (clamped to 0-10 range)
    cfo_score = max(0, min(10, 10 * (1 - metrics["cost"] / 8.0)))
    cso_score = max(0, min(10, 10 * (1 - metrics["false_negatives"] / 250)))
    relations_score = max(0, min(10, 10 * (1 - metrics["flagged"] / 1000)))
    fairness_score = max(0, min(10, 10 * (1 - disparity / 30)))

    overall_score = np.mean([cfo_score, cso_score, relations_score, fairness_score])

    return {
        "cfo": round(cfo_score, 1),
        "cso": round(cso_score, 1),
        "relations": round(relations_score, 1),
        "fairness": round(fairness_score, 1),
        "overall": round(overall_score, 1)
    }


def find_best_balanced_threshold() -> float:
    """
    Find the threshold that maximizes the minimum stakeholder score.
    This represents the most balanced option across all perspectives.

    Returns:
        The threshold value with the best balance
    """
    best_threshold = 0.60
    best_min_score = 0

    # Check all thresholds from 0.45 to 0.75 in 0.01 increments
    for thresh_int in range(45, 76):
        threshold = thresh_int / 100
        scores = calculate_stakeholder_scores(threshold)
        min_score = min(scores["cfo"], scores["cso"], scores["relations"], scores["fairness"])

        if min_score > best_min_score:
            best_min_score = min_score
            best_threshold = threshold

    return best_threshold


def get_delta_vs_reference(
    current_threshold: float,
    reference_threshold: float = 0.60
) -> Dict[str, float]:
    """
    Calculate the delta (change) in metrics vs a reference threshold.

    Args:
        current_threshold: The current threshold value
        reference_threshold: The reference threshold to compare against

    Returns:
        Dictionary with delta values for key metrics
    """
    current = get_metrics_for_threshold(current_threshold)
    reference = get_metrics_for_threshold(reference_threshold)

    return {
        "flagged": current["flagged"] - reference["flagged"],
        "flagged_pct": current["flagged_pct"] - reference["flagged_pct"],
        "cost": current["cost"] - reference["cost"],
        "false_positives": current["false_positives"] - reference["false_positives"],
        "false_negatives": current["false_negatives"] - reference["false_negatives"],
        "accuracy": current["accuracy"] - reference["accuracy"]
    }
