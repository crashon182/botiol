from bot_trader.backtest.engine import BacktestEngine, BacktestResult
from bot_trader.strategies.ema_rsi_trend import EMARSITrendStrategy


def test_backtest_engine_runs_without_errors(trending_up_dataframe):
    strategy = EMARSITrendStrategy()
    engine = BacktestEngine(strategy=strategy, initial_capital=100_000, min_bars_lookback=205)
    result = engine.run(symbol="TEST", data=trending_up_dataframe)
    assert isinstance(result, BacktestResult)
    assert result.symbol == "TEST"
    assert len(result.equity_curve) > 0


def test_backtest_equity_curve_starts_near_initial_capital(flat_dataframe):
    strategy = EMARSITrendStrategy()
    engine = BacktestEngine(strategy=strategy, initial_capital=50_000, min_bars_lookback=205)
    result = engine.run(symbol="TEST", data=flat_dataframe)
    # Sin señales de compra en mercado plano, el equity no debería alejarse
    # del capital inicial.
    assert abs(result.equity_curve.iloc[0] - 50_000) < 1000


def test_backtest_result_summary_contains_key_metrics(trending_up_dataframe):
    strategy = EMARSITrendStrategy()
    engine = BacktestEngine(strategy=strategy, initial_capital=100_000, min_bars_lookback=205)
    result = engine.run(symbol="TEST", data=trending_up_dataframe)
    summary = result.summary()
    assert "Retorno total" in summary
    assert "Drawdown máximo" in summary
    assert "Profit factor" in summary
