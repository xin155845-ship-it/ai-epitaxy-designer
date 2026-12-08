"""Persistent membership of expanded physical layers in a repeat block."""
from uuid import uuid4
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class PeriodMember(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    block: Annotated[str, Field(min_length=1, max_length=80)]
    cycle: Annotated[int, Field(ge=1, le=1000)]
    slot: Annotated[int, Field(ge=1, le=1000)]


def mark_repeated_layers(layers, start, width, cycles):
    block = uuid4().hex
    for offset in range(width * cycles):
        cycle, slot = divmod(offset, width)
        layers[start + offset]['period'] = dict(block=block, cycle=cycle + 1, slot=slot + 1)


def block_rows(layers, index):
    if not 0 <= index < len(layers) or layers[index].period is None:
        raise ValueError('请在已创建的周期块中选择一层')
    member = layers[index].period
    positions = [i for i, layer in enumerate(layers) if layer.period and layer.period.block == member.block]
    tags = [layers[i].period for i in positions]
    width = max(tag.slot for tag in tags)
    cycles = max(tag.cycle for tag in tags)
    if (cycles < 2 or len(tags) != cycles * width
            or positions != list(range(positions[0], positions[0] + len(tags)))
            or any((tag.cycle - 1) * width + tag.slot - 1 != i for i, tag in enumerate(tags))):
        raise ValueError('该周期块层序已改变。请重新定义周期块后再联改。')
    return [pos for pos in positions if layers[pos].period.slot == member.slot]


def edit_rows(layers, index, scope):
    candidates = block_rows(layers, index)
    if scope not in ('selected', 'all'):
        raise ValueError('请选择修改范围')
    rows = candidates if scope == 'all' else [index]
    if any(layers[i].locked for i in rows):
        raise ValueError('修改范围内有已锁定层，请先解锁或缩小范围')
    return rows


def neighboring_interfaces(rows, total):
    return sorted({(i, i+1) for row in rows for i in (row-1, row) if 0 <= i < total-1})


def clear_broken_groups(layers):
    """A deletion, move or insertion may dissolve a block. Never retarget it."""
    groups = {}
    for index, row in enumerate(layers):
        tag = row.get('period')
        if tag:
            groups.setdefault(tag['block'], []).append((index, tag['cycle'], tag['slot']))
    for entries in groups.values():
        start = entries[0][0]
        width = max(slot for _,_,slot in entries)
        cycles = max(cycle for _,cycle,_ in entries)
        if (cycles < 2 or len(entries) != cycles * width
                or any(i != start + n or (cycle-1)*width+slot-1 != n for n,(i,cycle,slot) in enumerate(entries))):
            for i,_,_ in entries:
                layers[i].pop('period',None)
