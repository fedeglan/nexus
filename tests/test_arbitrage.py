"""
Unit tests for the arbitrage edge detection module.
"""
import pytest
import config
from bot.arbitrage import (
    calculate_edge,
    implied_probability,
    find_best_opportunity,
    _logistic,
)


class TestImpliedProbability:
    def test_zero_change_gives_fifty_percent(self):
        p_up = implied_probability(0.0, "UP")
        p_down = implied_probability(0.0, "DOWN")
        assert abs(p_up - 0.5) < 0.01
        assert abs(p_down - 0.5) < 0.01

    def test_strong_positive_move_increases_up_probability(self):
        p = implied_probability(1.0, "UP")
        assert p > 0.7, f"Expected >0.70, got {p:.3f}"

    def test_strong_negative_move_increases_down_probability(self):
        p = implied_probability(-1.0, "DOWN")
        assert p > 0.7, f"Expected >0.70, got {p:.3f}"

    def test_probabilities_are_complementary(self):
        for change in [-1.0, -0.5, 0.0, 0.5, 1.0]:
            p_up = implied_probability(change, "UP")
            p_down = implied_probability(change, "DOWN")
            assert abs(p_up + p_down - 1.0) < 1e-9

    def test_probability_bounded_zero_to_one(self):
        for change in [-5.0, -1.0, 0.0, 1.0, 5.0]:
            for direction in ["UP", "DOWN"]:
                p = implied_probability(change, direction)
                assert 0 < p < 1, f"Out of bounds: {p} for change={change} dir={direction}"


class TestCalculateEdge:
    def test_positive_move_positive_up_edge(self):
        edge = calculate_edge(price_change_pct=0.5, market_mid=0.50, direction="UP")
        assert edge > 0, f"Expected positive edge, got {edge:.4f}"

    def test_negative_move_positive_down_edge(self):
        edge = calculate_edge(price_change_pct=-0.5, market_mid=0.50, direction="DOWN")
        assert edge > 0, f"Expected positive edge, got {edge:.4f}"

    def test_edge_below_threshold_for_small_move(self):
        # 0.05% move is noise — should produce edge below default 3% threshold
        edge = calculate_edge(price_change_pct=0.05, market_mid=0.50, direction="UP")
        assert abs(edge) < 0.03, f"Edge too large for tiny move: {edge:.4f}"

    def test_large_move_produces_large_edge(self):
        edge = calculate_edge(price_change_pct=2.0, market_mid=0.50, direction="UP")
        assert edge > 0.20, f"Expected large edge for 2% move, got {edge:.4f}"

    def test_no_edge_when_market_correctly_priced(self):
        # 0.6% up move → implied prob ~0.77; market already at 0.80 → edge is negative
        edge = calculate_edge(price_change_pct=0.6, market_mid=0.80, direction="UP")
        assert edge < 0.0, f"Market overpriced vs signal, edge should be negative: {edge:.4f}"

    def test_direction_correct_for_negative_move_up_contract(self):
        # A downward move should give negative edge on UP
        edge = calculate_edge(price_change_pct=-1.0, market_mid=0.50, direction="UP")
        assert edge < 0, f"Expected negative edge for downward move on UP contract: {edge:.4f}"


class TestFindBestOpportunity:
    def test_strong_up_move_finds_up_opportunity(self):
        result = find_best_opportunity(
            price_change_pct=0.8,
            up_mid=0.50,
            down_mid=0.50,
            edge_threshold=0.03,
        )
        assert result is not None
        direction, edge = result
        assert direction == "UP"
        assert edge > 0.03

    def test_strong_down_move_finds_down_opportunity(self):
        result = find_best_opportunity(
            price_change_pct=-0.8,
            up_mid=0.50,
            down_mid=0.50,
            edge_threshold=0.03,
        )
        assert result is not None
        direction, edge = result
        assert direction == "DOWN"
        assert edge > 0.03

    def test_small_move_returns_none(self):
        # 0.05% move → edge < 3% default threshold → no opportunity
        result = find_best_opportunity(
            price_change_pct=0.05,
            up_mid=0.50,
            down_mid=0.50,
            edge_threshold=0.03,
        )
        assert result is None

    def test_high_threshold_filters_moderate_edge(self):
        # 0.3% move → edge ~0.15; but threshold=0.20 filters it out
        result = find_best_opportunity(
            price_change_pct=0.3,
            up_mid=0.50,
            down_mid=0.50,
            edge_threshold=0.20,
        )
        assert result is None

    def test_returns_best_direction(self):
        # DOWN has more mispricing: BTC fell but DOWN is still priced at only 0.45
        result = find_best_opportunity(
            price_change_pct=-0.6,
            up_mid=0.60,
            down_mid=0.40,   # stale — DOWN should be higher
            edge_threshold=0.03,
        )
        assert result is not None
        direction, _ = result
        assert direction == "DOWN"


class TestConfigurableSigmoid:
    def test_default_k_matches_original(self):
        """With SIGMOID_K=4.0, SIGMOID_SCALE=2.0: results match hardcoded behavior."""
        p = implied_probability(0.5, "UP")
        # sigmoid(0.25, k=4) = 1/(1+exp(-1)) ≈ 0.7311
        assert abs(p - 0.7311) < 0.01

    def test_higher_k_steeper_sigmoid(self):
        original_k = config.SIGMOID_K
        try:
            config.SIGMOID_K = 8.0
            p_steep = implied_probability(0.5, "UP")
            config.SIGMOID_K = 4.0
            p_normal = implied_probability(0.5, "UP")
            assert p_steep > p_normal
        finally:
            config.SIGMOID_K = original_k

    def test_larger_scale_flatter_response(self):
        original_scale = config.SIGMOID_SCALE
        try:
            config.SIGMOID_SCALE = 4.0
            p_flat = implied_probability(0.5, "UP")
            config.SIGMOID_SCALE = 2.0
            p_normal = implied_probability(0.5, "UP")
            assert p_flat < p_normal
        finally:
            config.SIGMOID_SCALE = original_scale

    def test_complementary_with_custom_params(self):
        original_k, original_s = config.SIGMOID_K, config.SIGMOID_SCALE
        try:
            config.SIGMOID_K = 6.0
            config.SIGMOID_SCALE = 3.0
            for change in [-1.0, -0.5, 0.0, 0.5, 1.0]:
                p_up = implied_probability(change, "UP")
                p_down = implied_probability(change, "DOWN")
                assert abs(p_up + p_down - 1.0) < 1e-9
        finally:
            config.SIGMOID_K = original_k
            config.SIGMOID_SCALE = original_s
