"""Triage: the bucket assignment for every thread (UC04).

Three engines share one contract - a thread gets exactly one bucket from the plan's
enum plus a one-line reason - and one fail-closed rule: an invalid SLM output falls
back to the rules baseline for that thread with a visible flag (A04).
"""
