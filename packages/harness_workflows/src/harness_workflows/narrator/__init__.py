"""Narrator (port of /home/jetson1/skills/narrator).

Keeps its own Redis pubsub (not via the bridge) for code locality.
Speaks on /brain/tts; uses the 11436 narrator shim by default.
"""
