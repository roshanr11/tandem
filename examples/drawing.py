"""One literal stroke. The endpoints are relative to a visibly selected canvas."""

from __future__ import annotations

import re
from dataclasses import replace

from aftertouch.adapters.rules import Rules
from aftertouch.steering import direct_request
from aftertouch.types import Op, Proposal, Role


class Drafter(Rules):
    capabilities = replace(Rules.capabilities, name="drafter", coordinates="window pixels")

    async def propose(self, request):
        text = direct_request(request.instruction)
        if not text.startswith("draw "):
            return await super().propose(request)
        words = re.fullmatch(
            r"draw with (.{1,48}) on (.{1,48}) from (\d{1,5}) (\d{1,5}) to (\d{1,5}) (\d{1,5})",
            text,
        )
        f = request.frame
        if words:
            tool = f.find(words[1], Role.BUTTON)
            paper = f.find(words[2], Role.CANVAS)
            if tool and tool.checked and paper:
                x, y = f.surface.local((paper.rect.x, paper.rect.y))
                a, b, c, d = map(int, words.groups()[2:])
                if max(a, c) < paper.rect.w and max(b, d) < paper.rect.h and (a, b) != (c, d):
                    return Proposal(
                        op=Op.DRAG, target=paper.name, point=(x + a, y + b), end=(x + c, y + d)
                    )
        return Proposal(op=Op.ASK, text="Select a tool and two distinct points inside one canvas.")
