"""Progress events an agent run sends to the page while it works."""


class AgentEventType:
    ROUND        = "round"          # a new request to the model starts (round number)
    THINKING     = "thinking"       # summarized thinking text, streamed
    TEXT         = "text"           # answer text, streamed (the report while it is written)
    TOOL_STARTED = "tool_started"   # a tool is about to run (name, input)
    TOOL_DONE    = "tool_done"      # a tool finished (name, ok, summary)
    REPORT       = "report"         # final report (stream endpoint only)
    ERROR        = "error"          # the run failed (stream endpoint only)


STREAM_MEDIA_TYPE = "application/x-ndjson"   # one JSON event per line
STREAM_POLL_SECONDS = 0.2                    # how often the stream endpoint drains events
