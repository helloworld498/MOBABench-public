"""Evaluation layer: scripted policies, scenario generators, screening, scoring.

Nothing in this package that implements a Controller may touch a Sim object or
a scenario's `meta`; controllers work from `static` + `obs` only. The harness
modules (matrix, screen, batch, verify) are the only ones that run the engine.
"""
