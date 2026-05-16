"""Swarm bus: bridges local Redis channels to cross-bot MQTT (planning §16.2)."""

from harness_control.swarm.swarm_bridge import SwarmBridge
from harness_control.swarm.topic_map import TopicMap, TopicMapEntry

__all__ = ["SwarmBridge", "TopicMap", "TopicMapEntry"]
