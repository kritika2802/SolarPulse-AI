"""Streaming telemetry (Milestone 6b): an Event Hubs replay of historical observations and a
consumer that lands validated micro-batches in bronze.

The Kaggle data is historical. Replayed events are labelled ``replayed_historical=True`` so they
are never mistaken for live plant telemetry.
"""
