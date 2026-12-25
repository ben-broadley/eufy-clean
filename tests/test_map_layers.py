"""Robots that send floor, rooms and zones as separate frames (Omni S2)."""

import pytest

from custom_components.robovac_mqtt.api.map_stream import (
    MapData,
    MapLayers,
    render_map_png,
)
from custom_components.robovac_mqtt.proto.cloud import stream_pb2
from custom_components.robovac_mqtt.utils import encode_varint


def _hex(msg) -> str:
    body = msg.SerializeToString()
    return (encode_varint(len(body)) + body).hex()


OUTSIDE = 32 << 2


@pytest.fixture
def frames():
    outline = stream_pb2.RoomOutline(
        width=4,
        height=2,
        origin={"x": -5, "y": 0},
        pixels=bytes([OUTSIDE, 4, 4, 8, OUTSIDE, 4, 12, 8]),
        pixel_size=8,
    )
    rooms = stream_pb2.RoomParams(
        map_id=5,
        rooms=[
            {"id": 3, "scene": {"type": 3}},
            {"id": 1, "scene": {"type": 3}},
            {"id": 2, "name": "Den", "scene": {"type": 2}},
        ],
    )
    zones = stream_pb2.RestrictedZone(
        virtual_walls=[{"p0": {"x": 1, "y": 2}, "p1": {"x": 3, "y": 4}}]
    )
    return {4: outline, 5: rooms, 6: zones}


@pytest.mark.parametrize("order", [(4, 5, 6), (6, 5, 4)])
def test_layers_join_in_any_order(frames, order):
    layers = MapLayers()
    for ch in order:
        assert layers.feed("T2081", ch, _hex(frames[ch]))
    # Unnamed rooms of one type are numbered; a real name is kept.
    assert layers.room_names() == {1: "Bathroom 1", 2: "Den", 3: "Bathroom 2"}

    md = MapData(raw_pixels=b"\xaa", width=3, height=1, origin_x=0, origin_y=0)
    layers.apply(md)
    # Outside is cleared, rooms are kept.
    assert [v >> 2 for v in md.room_pixels] == [0, 1, 1, 2, 0, 1, 3, 2]
    # The outline starts one cell left of the floor, so floor cell 0 is column 1.
    assert md.room_id_at_normalized(0.0, 0.5) == 1
    assert md.room_id_at_normalized(1.0, 0.5) == 2
    assert md.virtual_walls == [((1, 2), (3, 4))]
    assert render_map_png(md)[:4] == b"\x89PNG"


def test_other_models_and_channels_are_untouched(frames):
    layers = MapLayers()
    assert not layers.feed("T2351", 4, _hex(frames[4]))
    assert not layers.feed("T2081", 2, _hex(frames[4]))


def test_bad_frame_keeps_the_last_good_layer(frames):
    layers = MapLayers()
    layers.feed("T2081", 4, _hex(frames[4]))
    layers.feed("T2081", 5, _hex(frames[5]))
    broken = stream_pb2.RoomOutline(width=9, height=9, pixels=b"\x01", pixel_size=1)
    assert layers.feed("T2081", 4, _hex(broken))
    md = MapData(raw_pixels=b"\xaa", width=3, height=1)
    layers.apply(md)
    assert md.room_outline_width == 4
