"""Lark grammars for the supported PlantUML subsets (PLAN §5.2).

One small LALR grammar per diagram family, applied to one *statement* at a time: PlantUML is
line-oriented, so block structure (composite states, if/endif, alt/end) is handled by the builders
in :mod:`specwright.ingest.puml.parser`, not by the grammar. Anything a grammar rejects is reported
as unsupported syntax (never silently dropped) and lowers the diagram's confidence.
"""

from __future__ import annotations

from functools import cache

from lark import Lark

# --------------------------------------------------------------------------- state diagrams
STATE_GRAMMAR = r"""
start: transition | state_decl | state_desc | composite_open | composite_close

transition: endpoint ARROW endpoint (":" LABEL)?
state_decl: "state" (QUOTED "as" ID | QUOTED | ID) STEREO? COLORS?
composite_open: "state" (QUOTED "as" ID | QUOTED | ID) STEREO? COLORS? "{"
composite_close: "}"
state_desc: endpoint ":" LABEL

endpoint: STAR | HIST | QUOTED | ID

STAR: "[*]"
HIST: /\[H\*?\]/
QUOTED: /"[^"]*"/
ID: /[A-Za-z_][\w.]*/
STEREO: /<<[^>]*>>/
COLORS: /#[\w;|\/#]+/
ARROW: /<?[-.]+(?:\[[^\]]*\])?[a-zA-Z]*(?:\[[^\]]*\])?[-.]*>?/
LABEL: /[^\n]+/

%import common.WS_INLINE
%ignore WS_INLINE
"""

# --------------------------------------------------------------------------- sequence diagrams
SEQUENCE_GRAMMAR = r"""
start: participant | message | group_open | group_else | group_end | activation

participant: KIND (QUOTED "as" ID | ID "as" QUOTED | QUOTED | ID) STEREO? COLORS?
message: pid ARROW pid (":" LABEL)?
group_open: GROUP LABEL?
group_else: "else" LABEL?
group_end: "end"
activation: ACT pid? COLORS?

pid: QUOTED | ID
KIND.2: /(participant|actor|boundary|control|entity|database|collections|queue)\b/
GROUP.2: /(alt|opt|loop|par|critical|break|group)\b/
ACT.2: /(activate|deactivate|destroy|return)\b/
QUOTED: /"[^"]*"/
ID: /[A-Za-z_][\w.]*/
STEREO: /<<[^>]*>>/
COLORS: /#[\w;|\/#]+/
ARROW: /<{1,2}[-.]{1,2}[xo]?|[-.]{1,2}(?:\[[^\]]*\])?(?:>{1,2}[xo]?|[\\\/]{1,2}|[xo]>?)/
LABEL: /[^\n]+/

%import common.WS_INLINE
%ignore WS_INLINE
"""

# --------------------------------------------------------------------------- activity diagrams
ACTIVITY_GRAMMAR = r"""
start: action | arrow_label | if_stmt | elseif_stmt | else_stmt | endif_stmt
     | while_stmt | endwhile_stmt | repeat_stmt | repeatwhile_stmt
     | fork_stmt | forkagain_stmt | endfork_stmt | terminal | partition | partition_close | swimlane
     | switch_stmt | case_stmt | endswitch_stmt

action: ACTION
arrow_label: ARROWLABEL
if_stmt: "if" "(" COND ")" ("then" ("(" COND ")")?)?
elseif_stmt: "elseif" "(" COND ")" ("then" ("(" COND ")")?)?
else_stmt: "else" ("(" COND ")")?
endif_stmt: "endif" | "end" "if"
while_stmt: "while" "(" COND ")" ("is" "(" COND ")")?
endwhile_stmt: "endwhile" ("(" COND ")")?
repeat_stmt: "repeat"
repeatwhile_stmt: "repeat" "while" "(" COND ")" ("is" "(" COND ")")? ("not" "(" COND ")")?
fork_stmt: "fork"
forkagain_stmt: "fork" "again" | "split" "again"
endfork_stmt: "end" "fork" | "end" "merge" | "end" "split"
switch_stmt: "switch" "(" COND ")"
case_stmt: "case" "(" COND ")"
endswitch_stmt: "endswitch"
terminal: TERM | "end"
partition: "partition" /[^{\n]+/ "{"
partition_close: "}"
swimlane: "|" /[^|\n]+/ "|"

ACTION: /:[^;]*;/
ARROWLABEL: /->[^;\n]*;/
COND: /[^()\n]+(?:\([^()\n]*\)[^()\n]*)*/
TERM.2: /(start|stop|detach|kill)\b/

%import common.WS_INLINE
%ignore WS_INLINE
"""


@cache
def state_parser() -> Lark:
    return Lark(STATE_GRAMMAR, parser="lalr", start="start", maybe_placeholders=False)


@cache
def sequence_parser() -> Lark:
    return Lark(SEQUENCE_GRAMMAR, parser="lalr", start="start", maybe_placeholders=False)


@cache
def activity_parser() -> Lark:
    return Lark(ACTIVITY_GRAMMAR, parser="lalr", start="start", maybe_placeholders=False)
