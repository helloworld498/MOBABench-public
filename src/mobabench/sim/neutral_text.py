"""Rules text for the neutral objectives (neutrals.py) and for complete hero statistics (hero_stats.py).
Generated from the loaded numbers: the mechanical rule and nothing about its use."""
from __future__ import annotations

from . import ascension
from .combat_text import _ordinal

WORDS = {"damage_dealt_pct": "+%d%% damage dealt", "plating": "+%d Plating", "insulation": "+%d Insulation",
         "max_hp_pct": "+%d%% maximum hp", "speed_mc": "+%d speed_mc", "recovery": "+%d Recovery",
         "support_pct": "+%d%% healing and shielding done"}
DAMAGE = {"kinetic": "kinetic", "energy": "energy", "pure": "pure"}


def _bonus(b) -> str:
    return ", ".join(WORDS[k] % n for k, n in b.items())


def _attacks(part) -> str:
    out = ""
    h = part.get("heavy")
    if h:
        out += " Every %s basic attack of one fight deals %d%% damage" % (_ordinal(h["every"]), h["damage_pct"]) + (
            ", also to every other hero and minion within %g cells of its target." % h["radius"] if h["radius"] else ".")
    for p in part.get("pulses", ()):
        where = "its own cell" if p["center"] == "self" else "its target's cell"
        out += " %s: every %d ticks of a fight, %d %s damage to every hero and minion within %g cells of %s%s%s." % (
            p["id"].capitalize(), p["every_ticks"], p["damage"], DAMAGE[p["damage_type"]], p["radius"], where,
            " at the announcement, %d ticks later (shown in fields, with armed_in, to a team that sees that cell or has "
            "a hero inside the area)" % p["telegraph_ticks"]
            if p["telegraph_ticks"] else "",
            ", which are slowed by %d%% for %d ticks" % (p["slow_pct"], p["slow_ticks"]) if p["slow_pct"] else "")
    return out


def objective_lines(ms) -> list:
    n = ms.neutrals
    if n is None:
        return []
    cfg, kits = n.cfg, lambda part: ", ".join(part["kits"])
    leash = sorted({p["leash_range"] for p in cfg.values()})
    L = ["- Objectives are the neutral units of the sites in neutral_sites that have a type (%s); their numbers are "
         "in the kits. They are hostile to both teams and attack nobody who has not damaged them. An objective "
         "chooses, among the units that damaged it in this fight and are alive and within %s cells of its site, the "
         "nearest (then the one that dealt more, then the lowest id), and keeps it as "
         "long as that is true of it. When there is none, the fight is over: it has full hp at once, "
         "forgets who damaged it, its announced area damage is cancelled and it walks back. Area damage passes walls and "
         "does not hit structures."
         % (", ".join(sorted({s["type"] for s in n.sites})), " or ".join("%g" % r for r in leash)),
         "- An objective is captured by the team whose hit brings its hp to 0, whoever dealt the damage before. If "
         "both teams hit it on that same tick: the team that dealt more to it on that tick, then in the whole fight, "
         "then a random draw. Heroes of the capturing team receive gold where it says each, dead or alive; xp and "
         "other gold is split equally, rounded down, among its living heroes within %g cells, the killing hero "
         "always included." % ms.cfg["economy"]["share_radius"],
         "- Public for both teams at any time: when an objective appears, whether it is there, who captured it, "
         "next_spawn_tick, and captured (all rewards so far). hp, target, heavy_attack_in (1: the next basic attack "
         "is the stronger one) and abilities_in (ticks) of an objective are shown only while your team sees it. If "
         "a unit stands on the site, the objective appears on the nearest free cell."]
    if "convergence" in cfg or "warden" in cfg:
        L.append("- %s cannot be stunned%s." % (" and ".join(
            [k.capitalize() for k in ("convergence", "warden", "sovereign") if k in cfg]),
            "" if ms.hk is None else ", rooted, silenced or moved, but they can be slowed"))
    p = cfg.get("nests")
    if p:
        r = p["reward"]
        L.append("- Brood nests: one creature appears on each nest at ticks %s (%s). One that is still alive at the "
                 "next of these ticks disappears. Each is worth %d gold and %d xp, both split. Each capture gives, for "
                 "the rest of the match, minions of the team that spawn later +%d%% maximum hp and +%d percentage "
                 "points of their kit's damage. A team with %s captures has one more %s per lane in every wave whose "
                 "number is divisible by %s (only the last that applies)."
                 % (", ".join(map(str, p["spawn_ticks"])), kits(p), p["gold"], p["xp"], r["minion_hp_pct"],
                    r["minion_damage_pct"], " / ".join(str(a) for a, _ in r["every_waves"]), r["reinforcement"],
                    " / ".join(str(b) for _, b in r["every_waves"])))
    p = cfg.get("convergence")
    if p:
        a = p["ascension"]
        L.append("- Convergence: first at tick %d, then %d ticks after each capture (%s in this order).%s It pays %s "
                 "gold to each hero and %s xp, split. Each one has a variant (convergence_variant), drawn at random, never the same twice in "
                 "a match, and announced %d ticks before it appears. Its bonus is permanent and for every hero of the "
                 "capturing team: %s."
                 % (p["first_spawn_tick"], p["respawn_ticks"], kits(p), _attacks(p), " / ".join(map(str, p["gold"])),
                    " / ".join(map(str, p["xp"])), p["announce_ticks"],
                    "; ".join("%s %s" % (k, _bonus(v)) for k, v in p["variants"].items())))
        L.append("- Ascension: a team achieves it with its %s captured Convergence. After that no Convergence appears "
                 "any more%s." % (_ordinal(a["captures"]), ", and %d ticks later the Sovereign appears on the same site"
                                  % cfg["sovereign"]["after_ascension_ticks"] if "sovereign" in cfg else ""))
        L += ascension.lines(n.asc.combinations, ms.kits if ms.hk is None else ms.hk.kits, ms.hk is not None)
    p = cfg.get("warden")
    if p:
        b, s = p["buff"], p["buff"]["minion_shield"]
        L.append("- Warden: first at tick %d, then %d ticks after each capture, each time with %d more hp than the "
                 "time before.%s It pays %d gold to each hero and %d xp, split. Every hero of the team that is alive at "
                 "the capture has the buff warden for %d ticks or until it dies: +%d%% damage dealt, another +%d%% to "
                 "structures; its recall takes %d ticks; a minion of its team within %g cells of it gets a shield of "
                 "%d hp for %d ticks, renewed after that time, never added up."
                 % (p["first_spawn_tick"], p["respawn_ticks"], p["hp_growth"], _attacks(p), p["gold"][0], p["xp"][0],
                    b["ticks"], b["damage_dealt_pct"], b["structure_damage_pct"], b["recall_ticks"], s["radius"],
                    s["amount"], s["every_ticks"]))
    p = cfg.get("sovereign")
    if p:
        b = p["buff"]
        L.append("- Sovereign: first %d ticks after the first Ascension of either team, then %d ticks after each "
                 "capture, each time with %d more hp than the time before. Either team can capture it.%s It pays %d "
                 "gold to each hero and %d xp, split. Every hero of the team that is alive at the capture has the buff "
                 "sovereign for %d ticks or until it dies: its direct damage (all but this burn) to a unit other than a "
                 "structure makes it burn for %d ticks, %d%% of its maximum hp in all as pure damage, one part every %d "
                 "ticks (hit again: the duration starts anew, the damage does not add up); an enemy hero that "
                 "takes such damage and is below %d%% of its maximum hp after all hits of that tick dies (executed); and its steps that bring it nearer to "
                 "the nearest enemy hero its team sees are made with +%d%% speed."
                 % (p["after_ascension_ticks"], p["respawn_ticks"], p["hp_growth"], _attacks(p), p["gold"][0],
                    p["xp"][0], b["ticks"], b["burn_ticks"], b["burn_max_hp_pct"], b["burn_every_ticks"],
                    b["execute_below_pct"], b["pursuit_speed_pct"]))
    L.append("- Percentages of damage dealt from objectives add up and multiply every hit of the hero after the step "
             "structure resistance and before Plating or Insulation; damage_dealt_pct shows them.")
    return L


def stats_lines(ms) -> list:
    if not ms.mech.on.get("visible_stats"):
        return []
    return ["- Statistics. Every hero you see, of either team, is shown with its current hp, max_hp, mana, level, items, "
            "attributes (Force, Flux, Tempo, Precision, Breach, Disruption, Recovery), plating, insulation, speed_mc, "
            "damage_pct, basic_attack and buffs (temporary effects with ticks_left; for enemies without the effects "
            "that a cast started, except those of an Ascension, and without ticks_left of a used item)%s. They are the current "
            "values, with level, items and bonuses%s. With the numbers of the kits and the formulas above they give the damage of "
            "every ability. Gold, xp, ward charges, orders and item cooldowns of enemies are never shown."
            % ((", damage_dealt_pct and healing_and_shielding_pct", "; only basic_attack does not contain "
                "damage_dealt_pct yet") if ms.neutrals is not None else ("", "")),
            "- While your team does not see an enemy hero, enemies_remembered holds the values of its last sighting: "
            "last_seen_tick, position, hp, level, items and last_seen_stats. They do not change until it is seen "
            "again, whatever it buys or gains in the meantime; ticks_left in them counts from last_seen_tick."]
