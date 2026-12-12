"""Reading VALORANT's .vrf files: everything that can be read is, and a damaged part is skipped."""

import json
import os
import struct
import sys

import pytest
import sample_replays as sample

from scraper import vrf


@pytest.fixture
def save(tmp_path):
    def save(data, name=f"{sample.MATCH_ID}.vrf"):
        path = tmp_path / name
        path.write_bytes(data)
        return path

    return save


def kinds(found):
    return [(event.kind, event.at_ms, event.words) for event in found.events]


def test_a_replay_gives_its_match_map_length_date_and_version(save):
    found = vrf.read(save(sample.replay()))

    assert found.map == "Haven"
    assert found.levels[0] == "/Game/Maps/Triad/Triad"
    assert found.match_id() == sample.MATCH_ID
    assert found.length_ms == 300_000
    assert found.recorded_at.isoformat() == "2026-11-20T19:03:12"
    assert (found.game_version, found.engine) == ("13.10", "5.3.2")
    assert found.branch == "++Ares-Core+release-13.10"
    assert found.agents() == ["Jett", "Sova"]
    assert found.chunks == {"events": 14, "network_data": 15, "checkpoints": 1}
    assert (found.live, found.encrypted, found.problems) == (False, False, [])


def test_the_timeline_is_read_with_what_each_event_carries(save):
    found = vrf.read(save(sample.replay()))

    assert kinds(found)[:6] == [
        ("round_start", 1_000, (0,)),
        ("kill", 46_000, (101, 102)),
        ("kill", 48_500, (103, 101)),
        ("ultimate", 60_000, (103,)),
        ("plant", 80_000, ()),
        ("detonation", 125_000, ()),
    ]
    assert [event.kind for event in found.events].count("round_start") == 3


def test_the_match_id_comes_from_the_header_then_the_replays_own_name(save):
    other = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    in_header = vrf.read(save(sample.replay(start=sample.info(name=other))))
    by_name = vrf.read(
        save(sample.replay(head=sample.header(game_data=()), start=sample.info(name=other.upper())))
    )
    neither = vrf.read(
        save(sample.replay(head=sample.header(game_data=()), start=sample.info(name="Match")))
    )

    assert in_header.match_id() == sample.MATCH_ID
    assert by_name.match_id() == other
    assert neither.match_id() is None


@pytest.mark.parametrize(
    ("level", "name", "known"),
    [
        ("/Game/Maps/Duality/Duality", "Bind", True),
        ("/game/maps/bonsai/bonsai", "Split", True),
        ("/Game/Maps/Plummet/Plummet", "Summit", True),
        ("/Game/Maps/Rook/Rook", "Corrode", True),
        ("/Game/Maps/Newplace/Newplace", "Newplace", False),
    ],
)
def test_a_map_is_named_from_its_level(level, name, known):
    assert vrf.map_name(level) == name
    assert vrf.known_level(level) is known


@pytest.mark.parametrize(
    "game_data",
    [
        {
            "playerLoadouts": {
                "aaa": {"characterId": sample.JETT},
                "bbb": {"CharacterID": sample.SOVA},
            }
        },
        [
            {"Subject": "aaa", "characterId": sample.JETT},
            {"subject": "bbb", "characterId": sample.SOVA},
        ],
        {
            "teams": [{"players": [{"subject": "aaa", "characterId": sample.JETT.upper()}]}],
            "more": [{"subject": "bbb", "characterId": sample.SOVA}],
        },
    ],
)
def test_the_agents_are_found_in_any_shape_of_loadouts(game_data):
    found = vrf.VrfReplay(size=0, game_data=[json.dumps(game_data)])

    assert found.agents() == ["Jett", "Sova"]


def test_loadouts_are_read_around_other_text_and_counted_once_per_player():
    loadout = json.dumps([{"subject": "aaa", "characterId": sample.JETT}])
    found = vrf.VrfReplay(
        size=0, game_data=[f"playerLoadouts={loadout};", loadout, "not json {", "competitive"]
    )

    assert found.agents() == ["Jett"]


def test_an_agent_not_known_here_is_named_by_its_id():
    new = "12345678-1234-1234-1234-123456789abc"
    found = vrf.VrfReplay(size=0, game_data=[json.dumps([{"characterId": new}])])

    assert found.agents() == [f"unknown agent {new}"]


def test_a_header_from_before_12_06_has_no_block_of_riots_own(save):
    old = vrf.read(save(sample.replay(head=sample.header(branch="++Ares-Core+release-12.05"))))
    new = vrf.read(save(sample.replay(head=sample.header(branch="++Ares-Core+release-12.06"))))

    assert (old.map, old.game_version, old.problems) == ("Haven", "12.05", [])
    assert (new.map, new.game_version, new.problems) == ("Haven", "12.06", [])


@pytest.mark.parametrize(
    ("branch", "riot_block"),
    [
        ("++Ares-Core+release-12.05", True),
        ("++Ares-Core+release-13.10", False),
        ("++Ares-Core+main", True),
        ("++Ares-Core+release-china-13.05", True),
    ],
)
def test_a_header_is_read_whichever_layout_it_has(branch, riot_block, save):
    head = sample.header(branch=branch, riot_block=riot_block)

    found = vrf.read(save(sample.replay(head=head)))

    assert (found.map, found.agents(), found.problems) == ("Haven", ["Jett", "Sova"], [])


@pytest.mark.parametrize("version", [13, 16, 17, 18, 19])
def test_a_header_of_any_version_from_13_is_read(version, save):
    found = vrf.read(save(sample.replay(head=sample.header(version=version))))

    assert (found.map, found.problems) == ("Haven", [])


def test_a_header_that_cannot_be_read_leaves_the_rest_readable(save):
    head = sample.header()[:40]

    found = vrf.read(save(sample.replay(head=head)))

    assert found.map is None
    assert found.agents() == []
    assert len(found.events) == 14
    assert found.problems == [
        (
            "The header could not be read, because it ends sooner than its layout says, so the "
            "map, game version and agents are not known. The rest of the file was still read."
        )
    ]


@pytest.mark.parametrize(
    ("head", "why"),
    [
        (b"\0" * 64, "it does not start the way a replay header does"),
        (struct.pack("<II", vrf.HEADER_MAGIC, 12) + bytes(64), "its version, 12, is older"),
        (sample.header(levels=("Triad",)), "the map it names is not a map"),
        (sample.header(levels=()), "the map it names is not a map"),
    ],
)
def test_a_header_that_is_not_one_says_why(head, why, save):
    found = vrf.read(save(sample.replay(head=head)))

    assert why in found.problems[0]
    assert len(found.events) == 14


def test_a_header_far_too_big_is_not_read(save, monkeypatch):
    monkeypatch.setattr(vrf, "_MAX_HEADER", 100)

    found = vrf.read(save(sample.replay()))

    assert found.map is None
    assert "far bigger than a real one" in found.problems[0]
    assert len(found.events) == 14


def test_a_file_without_a_header_says_what_is_missing(save):
    data = sample.info() + sample.chunk(vrf.EVENT, sample.event("roundStarted", 1_000, (0,)))

    found = vrf.read(save(data))

    assert kinds(found) == [("round_start", 1_000, (0,))]
    assert found.problems == [
        "The file has no header, so its map, game version and agents are not known."
    ]


def test_a_second_header_is_passed_over(save):
    second = sample.chunk(vrf.HEADER, sample.header(levels=("/Game/Maps/Jam/Jam",)))

    found = vrf.read(save(sample.replay(tail=second)))

    assert found.map == "Haven"
    assert found.chunks["other"] == 1


def test_an_event_that_cannot_be_read_is_left_out_and_the_rest_are_read(save):
    broken = sample.text("id") + struct.pack("<i", 1 << 30)
    data = sample.replay(tail=sample.chunk(vrf.EVENT, broken))

    found = vrf.read(save(data))

    assert len(found.events) == 14
    assert found.problems == ["1 of the 15 events could not be read and is left out."]


@pytest.mark.parametrize(
    "body",
    [
        sample.payload("characterDeath", 9_000, (1, 2), name="EReplayEventGroup::Other"),
        sample.payload("characterDeath", 9_000, (1, 2, 3)),
        sample.payload("characterDeath", 9_000, (1, 2), seconds=9.5),
        sample.payload("characterDeath", 9_000, (1, 2), seconds=8.5),
        sample.payload("characterDeath", 9_000, (1, 2)) + b"\0",
        sample.payload("characterDeath", 9_000, (1, 2), seconds=float("nan")),
        b"\1\2",
    ],
)
def test_an_event_laid_out_another_way_keeps_its_time_but_not_its_numbers(body, save):
    data = sample.replay(
        timeline=(), tail=sample.chunk(vrf.EVENT, sample.event("characterDeath", 9_000, body=body))
    )

    found = vrf.read(save(data))

    assert kinds(found) == [("kill", 9_000, None)]
    assert found.problems == [
        (
            "Some events are laid out differently from what this reader knows (kill 1), so what "
            "they carry, such as who killed whom, is missing for them. When each one happened "
            "is still known."
        )
    ]


def test_a_renumbered_tag_still_reads(save):
    body = sample.payload("characterDeath", 9_000, (1, 2), tag=77)
    data = sample.replay(
        timeline=(), tail=sample.chunk(vrf.EVENT, sample.event("characterDeath", 9_000, body=body))
    )

    assert kinds(vrf.read(save(data))) == [("kill", 9_000, (1, 2))]


def test_an_event_of_a_kind_not_known_here_is_kept_by_its_name(save):
    body = sample.payload("bombCarrierChanged", 9_000, (5,), name="EReplayEventGroup::Carrier")
    data = sample.replay(
        timeline=(),
        tail=sample.chunk(vrf.EVENT, sample.event("bombCarrierChanged", 9_000, body=body)),
    )

    found = vrf.read(save(data))

    assert kinds(found) == [("bombCarrierChanged", 9_000, None)]
    assert found.problems == []


def test_a_file_cut_short_keeps_everything_before_the_cut(save):
    last = sample.chunk(vrf.EVENT, sample.event("spikePlanted", 290_000))

    found = vrf.read(save(sample.replay(tail=last[:-10])))

    assert len(found.events) == 14
    assert found.map == "Haven"
    assert len(found.problems) == 1
    assert found.problems[0].startswith("The file is cut short or damaged")
    assert "Everything before it was read, and the last" in found.problems[0]


def test_a_file_ending_in_part_of_a_chunk_says_so(save):
    found = vrf.read(save(sample.replay(tail=b"\1\2\3\4\5")))

    assert len(found.events) == 14
    assert found.problems == [
        (
            "The file ends with 5 bytes that are not a whole chunk, the way a replay that was "
            "cut short does."
        )
    ]


def test_a_chunk_with_a_size_below_zero_stops_reading_there(save):
    found = vrf.read(save(sample.replay(tail=struct.pack("<Ii", vrf.EVENT, -5) + b"x" * 40)))

    assert len(found.events) == 14
    assert "a chunk there gives its size as below zero." in found.problems[0]


def test_chunks_of_other_kinds_are_passed_over(save):
    other = sample.chunk(0xFFFFFFFF, b"old header") + sample.chunk(77, b"")
    found = vrf.read(
        save(
            sample.replay(
                tail=other + sample.chunk(vrf.EVENT, sample.event("spikePlanted", 290_000))
            )
        )
    )

    assert found.chunks["other"] == 2
    assert kinds(found)[-1] == ("plant", 290_000, ())


def test_reading_stops_after_far_more_chunks_than_a_match_has(save, monkeypatch):
    monkeypatch.setattr(vrf, "_MAX_CHUNKS", 5)

    found = vrf.read(save(sample.replay()))

    assert sum(found.chunks.values()) == 4
    assert found.problems[0].startswith("Reading stopped after 5 chunks")


def test_only_so_many_events_are_kept(save, monkeypatch):
    monkeypatch.setattr(vrf, "_MAX_EVENTS", 3)

    found = vrf.read(save(sample.replay()))

    assert len(found.events) == 3
    assert "Only the first 3 events were kept" in found.problems[0]


def test_an_event_chunk_far_too_big_is_not_read(save, monkeypatch):
    monkeypatch.setattr(vrf, "_MAX_EVENT", 10)

    found = vrf.read(save(sample.replay()))

    assert found.events == []
    assert found.problems == ["14 of the 14 events could not be read and are left out."]


def test_an_encrypted_replay_still_says_when_things_happened(save):
    scrambled = b"\x8f" * 48
    timeline = sample.chunk(vrf.EVENT, sample.event("characterDeath", 9_000, body=scrambled))
    start = sample.info(encrypted=True, key=b"k" * 32)

    found = vrf.read(save(sample.replay(start=start, timeline=(), tail=timeline)))

    assert found.encrypted is True
    assert kinds(found) == [("kill", 9_000, None)]
    assert found.problems == [
        (
            "The replay is encrypted, so what the events carry, such as who killed whom, cannot "
            "be read. When each one happened still can."
        )
    ]


def test_a_replay_still_being_recorded_says_it_may_stop_early(save):
    found = vrf.read(save(sample.replay(start=sample.info(live=True))))

    assert found.live is True
    assert found.problems == [
        "The replay is marked as still being recorded, so it may stop before the match did."
    ]


@pytest.mark.parametrize(("ticks", "length_ms"), [(0, 0), (-5, -1), (2**63 - 1, 300_000)])
def test_dates_and_lengths_that_cannot_be_real_are_left_out(ticks, length_ms, save):
    found = vrf.read(save(sample.replay(start=sample.info(ticks=ticks, length_ms=length_ms))))

    assert found.recorded_at is None
    assert found.length_ms == (None if length_ms <= 0 else length_ms)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"", "is too short to be a replay."),
        (struct.pack("<I", vrf.FILE_MAGIC), "is too short to be a replay."),
        (struct.pack("<I", vrf.FILE_MAGIC) + b"\0\0\0", "is too short to be a replay."),
        (
            sample.info(layout=8),
            "a version of the format this reader does not know (8, where it knows 7)",
        ),
        (b"\0" * 4000, "is not a VALORANT replay: it does not start the way one does."),
        (
            struct.pack("<II", vrf.UNREAL_MAGIC, 7) + bytes(64),
            "is a replay from another Unreal Engine game",
        ),
        (
            struct.pack("<II", vrf.FILE_MAGIC, 8) + bytes(64),
            "a version of the format this reader does not know (8, where it knows 7)",
        ),
        (sample.info()[:60], "is damaged at its start, where it ends sooner than its layout says."),
        (
            struct.pack("<IIi", vrf.FILE_MAGIC, 7, 5000) + bytes(64),
            "is damaged at its start, where it gives a count of 5000",
        ),
        (
            sample.info(key=b"")[:-4] + struct.pack("<i", 5000),
            "gives a count of 5000, where at most 4096 make sense",
        ),
    ],
)
def test_a_file_that_cannot_be_found_into_is_refused_with_why(data, message, save):
    with pytest.raises(vrf.NotAReplayError) as refused:
        vrf.read(save(data))

    assert message in str(refused.value)


@pytest.mark.skipif(sys.platform == "win32", reason="pipes are made differently on Windows")
def test_a_pipe_in_place_of_a_replay_is_refused_without_waiting(tmp_path):
    pipe = tmp_path / "match.vrf"
    os.mkfifo(pipe)

    with pytest.raises(vrf.NotAReplayError, match="is not a file"):
        vrf.read(pipe)


def test_a_peek_reads_the_start_and_the_header_only(save):
    found = vrf.peek(save(sample.replay()))

    assert (found.map, found.match_id(), found.game_version) == ("Haven", sample.MATCH_ID, "13.10")
    assert found.events == []
    assert sum(found.chunks.values()) == 0
    assert found.problems == []


def test_a_peek_gives_up_on_a_header_that_does_not_come(save):
    data = sample.info() + sample.chunk(vrf.REPLAY_DATA, sample.network(0, 1)) * 40

    found = vrf.peek(save(data))

    assert found.map is None
    assert found.chunks["network_data"] == 16


@pytest.mark.parametrize(
    ("data", "text"),
    [
        (struct.pack("<i", 0), ""),
        (struct.pack("<i", 1) + b"\0", ""),
        (sample.text("Ascent"), "Ascent"),
        (sample.text("Été", wide=True), "Été"),
        (sample.text("Ab\0cd"), "Ab"),
        (struct.pack("<i", -3) + "a￿b".encode("utf-16-le"), "a"),
        (struct.pack("<i", -2) + b"\x00\xd8\x00\x00", "�"),
    ],
)
def test_unreal_strings_are_read_the_way_unreal_writes_them(data, text):
    assert vrf._Bytes(data).string() == text


@pytest.mark.parametrize(
    "data",
    [
        struct.pack("<i", -(2**31)),
        struct.pack("<i", 10) + b"short",
        struct.pack("<i", 1 << 21) + b"x" * 10,
        b"\1\2",
    ],
)
def test_an_unreal_string_that_cannot_be_one_is_damage(data):
    with pytest.raises(vrf._Damaged):
        vrf._Bytes(data).string()


@pytest.mark.parametrize(
    ("branch", "riot_block"),
    [
        ("++Ares-Core+release-11.06", False),
        ("++Ares-Core+release-12.05", False),
        ("++Ares-Core+release-12.06", True),
        ("++Ares-Core+release-13.10", True),
        ("++Ares-Core+release-china-13.05", True),
    ],
)
def test_the_branch_says_which_header_layout_to_read_first(branch, riot_block, save, monkeypatch):
    tried = []
    real = vrf._levels_and_game_data

    def read(data, offset, version, block):
        tried.append(block)
        return real(data, offset, version, block)

    monkeypatch.setattr(vrf, "_levels_and_game_data", read)

    found = vrf.read(save(sample.replay(head=sample.header(branch=branch))))

    assert found.map == "Haven"
    assert tried == [riot_block]


def test_a_header_that_fails_after_the_branch_keeps_the_game_version(save):
    head = sample.header(levels=("Triad",))

    found = vrf.read(save(sample.replay(head=head)))

    assert (found.game_version, found.engine, found.map) == ("13.10", "5.3.2", None)
    assert found.problems == [
        (
            "The header could not be read past the game version, because the map it names is "
            "not a map, so the map and agents are not known. The rest of the file was still read."
        )
    ]


def test_a_header_whose_game_data_cannot_be_read_keeps_the_map(save):
    # Version 17 headers end with the game data, so its count is the last four bytes.
    head = sample.header(game_data=(), version=17)[:-4] + struct.pack("<ii", 1, 99)

    found = vrf.read(save(sample.replay(head=head)))

    assert found.map == "Haven"
    assert found.agents() == []
    assert found.problems == [
        "The header's game data could not be read, so the agents are not known."
    ]


def test_a_file_read_to_its_end_says_so_and_a_cut_one_does_not(save):
    whole = vrf.read(save(sample.replay()))
    cut = vrf.read(save(sample.replay(tail=b"\1\2\3")))
    peeked = vrf.peek(save(sample.replay()))

    assert (whole.whole, cut.whole, peeked.whole) == (True, False, False)


def test_a_china_build_has_its_patch(save):
    head = sample.header(branch="++Ares-Core+release-china-13.05")

    assert vrf.read(save(sample.replay(head=head))).game_version == "13.05"


def test_a_branch_with_a_patch_number_far_too_long_has_no_version(save):
    head = sample.header(branch="++Ares-Core+release-1" + "0" * 5000 + ".10")

    found = vrf.read(save(sample.replay(head=head)))

    assert (found.game_version, found.map) == (None, "Haven")


def test_an_event_time_within_a_millisecond_of_its_chunk_keeps_its_numbers(save):
    body = sample.payload("characterDeath", 46_123, (101, 102), seconds=46.1239)
    tail = sample.chunk(vrf.EVENT, sample.event("characterDeath", 46_123, body=body))

    found = vrf.read(save(sample.replay(timeline=(), tail=tail)))

    assert kinds(found) == [("kill", 46_123, (101, 102))]
    assert found.problems == []


def test_an_event_whose_payload_size_is_damaged_keeps_its_kind_and_time(save):
    broken = (
        sample.text("id")
        + sample.text("roundStarted")
        + sample.text("")
        + struct.pack("<IIi", 9_000, 9_000, -1)
    )

    found = vrf.read(save(sample.replay(timeline=(), tail=sample.chunk(vrf.EVENT, broken))))

    assert kinds(found) == [("round_start", 9_000, None)]
    assert "laid out differently" in found.problems[0]


@pytest.mark.parametrize("cut", [1, 8])
def test_a_file_cut_a_few_bytes_short_says_so(cut, save):
    found = vrf.read(save(sample.replay()[:-cut]))

    assert len(found.problems) == 1
    assert found.problems[0].startswith("The file is cut short or damaged")


def test_the_sizes_in_a_problem_are_given_in_bytes_kilobytes_or_megabytes(save):
    head = sample.info() + sample.chunk(vrf.HEADER, sample.header())
    data = head + struct.pack("<Ii", vrf.REPLAY_DATA, 2_000_000) + b"x" * 1500

    found = vrf.read(save(data))

    assert found.problems[0].startswith(
        f"The file is cut short or damaged {len(head) / 1000:.1f} KB in:"
    )
    assert "claims 2.0 MB where 1.5 KB are left." in found.problems[0]


def test_an_empty_end_of_a_file_is_said_to_be_empty(save):
    found = vrf.read(save(sample.replay() + bytes(2_000_000)))

    assert len(found.events) == 14
    assert found.whole is False
    assert found.problems == [
        (
            "The last 2.0 MB of the file are empty, the way a download that was cut off leaves "
            "it. Everything before was read."
        )
    ]


def test_an_empty_chunk_in_the_middle_of_a_file_is_damage(save):
    found = vrf.read(save(sample.replay(tail=bytes(8) + b"more")))

    assert found.problems[0].startswith("The file is damaged")
    assert "where a chunk is empty" in found.problems[0]


@pytest.mark.parametrize(
    "branch",
    ["++Ares-Core+release-12.05", "++Ares-Core+release-12.06", "++Ares-Core+release-13.10"],
)
def test_a_header_naming_no_map_says_so_whichever_layout_it_has(branch, save):
    found = vrf.read(save(sample.replay(head=sample.header(branch=branch, levels=("Triad",)))))

    assert "because the map it names is not a map" in found.problems[0]


def test_two_players_on_the_same_agent_are_both_listed():
    loadouts = [
        {"subject": "aaa", "characterId": sample.JETT},
        {"subject": "bbb", "characterId": sample.JETT},
    ]

    assert vrf.VrfReplay(size=0, game_data=[json.dumps(loadouts)]).agents() == ["Jett", "Jett"]


def test_game_data_nested_too_deep_to_read_gives_no_agents():
    assert vrf.VrfReplay(size=0, game_data=["[" * 100_000]).agents() == []


def test_a_level_name_from_a_file_is_kept_short_and_printable():
    assert vrf.map_name("/Game/Maps/" + "x" * 5000) == "x" * 64
    assert vrf.map_name("/Game/Maps/New\x00\x1bPlace") == "NewPlace"
