# Changelog

## 0.2.0 (2026-11-03)
- Optimal whole shifts (`--shifts 4,8`) from the hourly roster, via an integer program with a totally unimodular constraint matrix; checked against brute force.
- `--traffic peak`: hourly rider speed multipliers.
- Planner stops with a clear explanation when a target is impossible even with zero waiting.
- Repair pass after the greedy roster.
- Lint (ruff), type checks (mypy) and a 90% coverage floor in CI.

## 0.1.0 (2026-11-02)
- First version: discrete-event simulation, Erlang C validation, greedy hourly roster planner, charts.
