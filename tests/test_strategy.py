from bot_trader.strategies.ema_rsi_trend import EMARSITrendStrategy


def test_no_signal_with_insufficient_history():
    strategy = EMARSITrendStrategy()
    import pandas as pd

    short_df = pd.DataFrame(
        {"open": [1, 2], "high": [1, 2], "low": [1, 2], "close": [1, 2], "volume": [10, 10]}
    )
    signal = strategy.generate_signal(symbol="TEST", data=short_df, has_open_position=False)
    assert signal is None


def test_flat_market_does_not_generate_buy_signal(flat_dataframe):
    strategy = EMARSITrendStrategy()
    signal = strategy.generate_signal(
        symbol="TEST", data=flat_dataframe, has_open_position=False
    )
    assert signal is None or signal.side != "buy"


def test_signal_structure_when_present(trending_up_dataframe):
    strategy = EMARSITrendStrategy()
    signal = strategy.generate_signal(
        symbol="TEST", data=trending_up_dataframe, has_open_position=False
    )
    if signal is not None:
        d = signal.to_dict()
        assert d["symbol"] == "TEST"
        assert d["side"] in {"buy", "sell"}
        assert 0.0 <= d["confidence"] <= 1.0
        assert "reason" in d


def test_exit_signal_on_stop_loss(trending_up_dataframe):
    strategy = EMARSITrendStrategy()
    last_close = float(trending_up_dataframe["close"].iloc[-1])
    signal = strategy.generate_signal(
        symbol="TEST",
        data=trending_up_dataframe,
        has_open_position=True,
        position_avg_price=last_close * 1.5,
        position_stop_loss=last_close * 1.5,  # stop loss muy por encima -> se dispara
        position_take_profit=last_close * 10,
    )
    assert signal is not None
    assert signal.side == "sell"
    assert "Stop loss" in signal.reason
