"""Project authored sequences into a single public collection per lecture."""

from collections import defaultdict
from copy import deepcopy

from .organization import collection_metadata, item_organization, labels


def _chapters(sequence, order):
    """Keep groupings only when their visible contents match playback."""
    chapters = sequence.get("chapters")
    if not isinstance(chapters, list):
        return []
    members = []
    for chapter in chapters:
        if not isinstance(chapter, dict) or not isinstance(items := chapter.get("lectures"), list):
            return []
        if sessions := chapter.get("sessions"):
            if not isinstance(sessions, list) or any(
                not isinstance(session, dict) or not isinstance(session.get("lectures"), list)
                for session in sessions
            ):
                return []
            if [item for session in sessions for item in session["lectures"]] != items:
                return []
        members.extend(items)
    if members != order:
        return []
    result = deepcopy(chapters)
    for chapter in result:
        chapter.pop("collection", None)
    return result


def listening_catalog(snapshot):
    """Return public collections, lecture homes, and links for old collection IDs."""
    authored = snapshot["courses"]
    lectures = snapshot["lectures"]
    aliases = {old: current for old, current in snapshot.get("aliases", {}).items() if old not in lectures}
    pack_titles = {row["id"]: row.get("title") for row in snapshot["packs"]}

    def namespace(key):
        return key.split(":", 1)[0]

    # Read original pack sequences first. Portable catalogs without one can
    # still supply an order through their other collection records.
    members = {}
    owned = defaultdict(dict)
    for key in sorted(authored, key=lambda key: not key.endswith(":main")):
        members[key] = list(dict.fromkeys(
            current for item in authored[key]["lectures"]
            if (current := aliases.get(item, item)) in lectures
        ))
        for item in members[key]:
            owned[namespace(item)].setdefault(item, None)

    courses, homes = {}, {}
    for key in authored:
        if key.endswith(":main"):
            owned.setdefault(namespace(key), {})
    for owner, entries in owned.items():
        key = f"{owner}:main"
        original = authored.get(key, {})
        inventory = list(entries)
        preferred = authored.get(original.get("parent_id"), {})
        # A complete, local curated sequence can supply the order and chapter
        # structure. Partial surveys leave the original sequence as the order.
        preferred_order = preferred.get("lectures", [])
        sequence = preferred if inventory and set(preferred_order) == entries.keys() else original
        order = sequence.get("lectures", [])
        if len(order) == len(inventory) and set(order) == entries.keys():
            inventory = list(order)
        course = dict(
            original,
            id=key,
            title=pack_titles.get(owner) or original.get("title", owner).removesuffix(" · Complete original sequence"),
            lectures=inventory,
        )
        for field in ("parent_id", "role", "chapters", "browse_sections", "guide_for"):
            course.pop(field, None)
        if chapters := _chapters(sequence, inventory):
            course["chapters"] = chapters
        for field in ("preparation_collections", "related_collections", "chronology"):
            if sequence.get(field):
                course[field] = sequence[field]
        courses[key] = course
        homes.update(dict.fromkeys(inventory, key))

    # An authored subject directory can remain as a page of links. Suppress its
    # empty source index when the directory's pack has no lecture contents.
    directories = {}
    for key, course in authored.items():
        if course.get("role") != "hub":
            continue
        organization = collection_metadata(course, namespace(key))
        if organization.get("guide_for") and organization.get("browse_sections"):
            courses[key] = dict(course, **organization, lectures=[])
            source_index = f"{namespace(key)}:main"
            if source_index in courses and not courses[source_index]["lectures"]:
                del courses[source_index]
                directories[source_index] = key

    previous_links = {}
    for key, lecture_ids in members.items():
        if key in courses:
            continue
        targets = list(dict.fromkeys(homes[item] for item in lecture_ids))
        local = f"{namespace(key)}:main"
        if not targets and (target := directories.get(local, local)) in courses:
            targets = [target]
        if targets:
            previous_links[key] = targets

    def destination(key):
        if key in courses:
            return key
        targets = previous_links.get(key, ())
        if len(targets) == 1:
            return targets[0]
        return key if key not in authored else None

    for key, course in courses.items():
        for field in ("related_collections", "preparation_collections"):
            if field in course:
                course[field] = list(dict.fromkeys(
                    target for ref in labels(course[field])
                    if (target := destination(ref)) and target != key
                ))
        if sections := course.get("browse_sections"):
            course["browse_sections"] = [
                dict(section, collections=targets)
                for section in sections
                if (targets := list(dict.fromkeys(
                    target for ref in section["collections"]
                    if (target := destination(ref)) and target != key
                )))
            ]

    return courses, homes, previous_links


def listening_organization(snapshot):
    """Retain subject and audience discovery from the authored material."""
    courses = [
        dict(row, **collection_metadata(row, key.split(":", 1)[0]))
        for key, row in snapshot["courses"].items()
    ]
    memberships, namespaces = defaultdict(list), defaultdict(list)
    lectures = snapshot["lectures"]
    aliases = {old: current for old, current in snapshot.get("aliases", {}).items() if old not in lectures}
    for course in courses:
        namespaces[course["id"].split(":", 1)[0]].append(course)
        for key in course["lectures"]:
            memberships[aliases.get(key, key)].append(course)
    return {
        key: item_organization(
            row, courses, memberships=memberships, namespaces=namespaces,
            include_discovery=False,
        )
        for key, row in lectures.items()
    }
