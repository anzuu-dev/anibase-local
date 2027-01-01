"""RSS choices for the single indexer owned by AniBase. Only Sonarr reads feeds."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Source:
    key: str
    label: str
    url: str


# Ordered by preference. M15.1 Batch B has not cleared a public preset yet.
# Add only reviewed sources with stable IDs and permission for automated use.
APPROVED: tuple[Source, ...] = ()
CUSTOM = "custom"
AUTO = "auto"


class SourceError(ValueError):
    pass


def selection(body):
    """Accept legacy URL-only requests, never a client override for a preset."""
    key = body.get("rss_source", CUSTOM)
    url = body.get("rss_url", "")
    if not isinstance(key, str) or not isinstance(url, str):
        raise SourceError("Choose a valid RSS source.")
    if key == CUSTOM:
        if not url.strip() or len(url) > 2048:
            raise SourceError("Enter a public HTTPS torrent RSS feed.")
        return {"rss_url": url.strip()}
    if url.strip():
        raise SourceError("Only Custom RSS accepts a feed URL.")
    if key == AUTO and not APPROVED:
        raise SourceError("No automatic RSS source is available. Choose Custom RSS.")
    if key != AUTO and not any(item.key == key for item in APPROVED):
        raise SourceError("This RSS source is unavailable. Choose another source.")
    return {"rss_source": key}


def candidates(options, previous):
    """Only an explicit Automatic choice authorizes trying other approved feeds."""
    key = options.get("rss_source", CUSTOM)
    if key == CUSTOM:
        return [Source(CUSTOM, "Custom RSS", selection(options)["rss_url"])]
    selection({"rss_source": key})
    if key == AUTO:
        preferred = previous.get("rss_active")
        return sorted(APPROVED, key=lambda item: item.key != preferred)
    return [item for item in APPROVED if item.key == key]


def saved_options(source, options, previous):
    if source.key == CUSTOM:
        return {"rss_url": source.url}
    result = {"rss_source": options["rss_source"], "rss_active": source.key, "rss_url": source.url}
    # Keep the user's last manual choice when switching back to a built-in feed.
    custom = custom_url(previous)
    if custom:
        result["custom_rss_url"] = custom
    return result


def custom_url(options):
    key = "rss_url" if options.get("rss_source", CUSTOM) == CUSTOM else "custom_rss_url"
    value = options.get(key)
    return value if isinstance(value, str) else ""


def describe(options):
    """UI metadata only. A saved custom URL always wins over a new default."""
    choices = [{"id": item.key, "label": item.label} for item in APPROVED]
    if choices:
        choices.insert(0, {"id": AUTO, "label": "Automatic"})
    choices.append({"id": CUSTOM, "label": "Custom RSS"})
    selected = options.get("rss_source", CUSTOM if options else choices[0]["id"])
    active = options.get("rss_active") if selected == AUTO else selected
    label = next((item.label for item in APPROVED
                  if item.key == active and item.url == options.get("rss_url")), None)
    if selected == CUSTOM and options.get("rss_url"):
        label = "Custom RSS"
    unavailable = bool(options) and selected != CUSTOM and not label
    return {"choices": choices, "selected": CUSTOM if unavailable else selected,
            "active": label, "unavailable": unavailable}
