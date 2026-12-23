"""What agents read about ranked hero kits: every ability and passive described from its numbers, and the rules
all of them share. The mechanical rule and nothing about its use."""
from __future__ import annotations

from .kit_data import is_ranked

SCALE = {"force_pct": "Force", "flux_pct": "Flux", "bonus_hp_pct": "bonus max hp", "plating_pct": "Plating"}
KEEP = ("id", "slot", "target", "range", "radius", "cooldown_ticks", "mana", "windup_ticks", "lock_ticks", "needs_los")


def n(v) -> str:
    return "/".join("%g" % x for x in v) if isinstance(v, list) else "%g" % v


def _amount(e) -> str:
    parts = ([n(e["base"])] if e["base"] else []) + ["%s%% of %s" % (n(e[k]), SCALE[k]) for k in SCALE if k in e]
    return " + ".join(parts)


def _damage(e) -> str:
    out = _amount(e)
    if "missing_hp_pct" in e:
        out += " + %s%% of the hp the target is missing (at most %s for a unit that is not a hero)" % (
            n(e["missing_hp_pct"]), n(e["missing_cap"]))
    return "%s %s damage" % (out, e.get("damage_type", "kinetic"))


def _effect(e, ab, name) -> str:
    kind, shape = e["type"], ab.get("shape")
    if kind == "damage":
        out = "deals " + _damage(e)
        if "wall" in e:
            out += ", %s more if the cell it is knocked to is a wall or structure" % n(e["wall"])
        if "drain_pct" in e:
            out += " and heals you for %s%% of the hp the hit took (for a quarter of that if the target is not a hero)" \
                % n(e["drain_pct"]) if e["drain_others_pct"] == 25 else ""
        return out
    if kind in ("stun", "root", "silence"):
        return "%ss for %s ticks" % (kind, n(e["ticks"]))
    if kind == "slow":
        return "slows by %s%%%s" % (n(e["slow_pct"]), " for %s ticks" % n(e["ticks"]) if "ticks" in e else "")
    if kind == "push":
        return "knocks it %s cell(s) %s" % (n(e["cells"]), "in the direction of the dash" if shape == "charge" else "away from you")
    if kind == "pull":
        return "pulls %s cell(s) toward %s" % (n(e["cells"]), "the target cell" if shape == "well" else "you")
    if kind == "shield":
        out = "gives a shield of %s for %s ticks" % (_amount(e), n(e["ticks"]))
        return out + (" and, if the target is not you, a shield of %s%% of that to you" % n(e["caster_pct"])
                      if "caster_pct" in e else "")
    if kind == "heal":
        return "heals %s%s" % (_amount(e), " (%s%% of that if the target is you)" % n(e["self_pct"]) if "self_pct" in e else "")
    if kind == "cleanse":
        return "removes stun, root and slows"
    if kind == "mark":
        return "marks it for %s ticks: your next hit on it with %s uses the mark up and deals %s in addition" % (
            n(e["ticks"]), " or ".join(e["used_by"]), _damage(e))
    return "for %s ticks you deal %s%% more damage to it and take %s%% less damage from it" % (
        n(e["ticks"]), n(e["deal_pct"]), n(e["take_pct"]))


def _buff(e, passive) -> str:
    parts = ["+%s %s" % (n(e[k]), word) for k, word in (
        ("plating", "Plating"), ("insulation", "Insulation"), ("tempo", "Tempo"), ("speed_mc", "speed_mc")) if k in e]
    if "speed_pct" in e:
        parts.append("%s%% movement speed" % n(e["speed_pct"]))
    if "attack_range" in e:
        parts.append("+%s range of the basic attack" % n(e["attack_range"]))
    out = "For %s ticks: %s" % (n(e["ticks"]), ", ".join(parts))
    if "siphon_pct" in e:
        out += "basic attacks heal you for %s%% of the hp their own kinetic hit took" % n(e["siphon_pct"])
    if "fill_passive" in e:
        out += "; %s is at its maximum at once and for all that time" % passive["id"]
    if "shorten" in e:
        out += "; each basic attack that hits a hero shortens the cooldown of %s by %s ticks" % (e["shorten"], n(e["shorten_ticks"]))
    if "extend_ticks" in e:
        out += ". Lasts %s ticks longer, once, if %s is at its maximum during it" % (n(e["extend_ticks"]), passive["id"])
    return out


def _own(e, passive) -> str:
    kind = e["type"]
    if kind == "buff":
        return _buff(e, passive)
    if kind == "redirect":
        return ("For %s ticks you take %s%% of the hp loss of other heroes of your team within %s cells in their place, at most %s "
                "in all; for hits of one tick that limit is used in the order of their ids. It is not reduced again, and your "
                "shields absorb it" % (
                    n(e["ticks"]), n(e["redirect_pct"]), n(e["range"]), _amount(e)))
    if kind == "store":
        return ("For %s ticks %s%% of the hp that enemy heroes take from you is stored, at most %s. Cast again from %s ticks after "
                "the first use, or when the time is over: every enemy within %s cells of you takes %s energy damage plus the "
                "stored amount. Your death ends it" % (n(e["ticks"]), n(e["store_pct"]), n(e["cap"]), n(e["recast_after"]),
                                                      n(e["radius"]), _amount(e)))
    if kind == "parry":
        return ("For %s ticks: the first attack or ability of a hero that is aimed at you or meets you as a bolt has no effect, "
                "its user is stunned for %s ticks and the stance ends. Of several on one tick it is an ability before a "
                "basic attack, then the one of the nearest hero, then of the hero with the lower number. Area abilities, fields and units that are not heroes "
                "are not parried" % (n(e["ticks"]), n(e["stun_ticks"])))
    if kind == "next_attack":
        return "Your next %sbasic attack%s that hit%s a unit other than a structure within %s ticks %s %s in addition" % (
            "" if e["charges"] == 1 else "%s " % n(e["charges"]), "" if e["charges"] == 1 else "s",
            "s" if e["charges"] == 1 else "", n(e["ticks"]), "deals" if e["charges"] == 1 else "each deal", _damage(e))
    if kind == "chase":
        return "For %s ticks, while your team sees the target, you gain %s speed_mc for steps that bring you closer to it" % (
            n(e["ticks"]), n(e["chase_mc"]))
    if kind == "beside_marked":
        return "If you end next to a hero with your %s mark, you gain %s speed_mc for %s ticks" % (
            e["mark"], n(e["speed_mc"]), n(e["ticks"]))
    return ""


def ability(ab, passive) -> str:
    """The description of one ability with ranks."""
    shape, who = ab.get("shape"), "enemy hero" if ab.get("heroes_only") else "enemy unit"
    does = ", ".join(_effect(e, ab, ab["id"]) for e in ab.get("effects", []))
    beside = "the free cell next to the %s that is nearest to you" % who
    S = []
    if shape == "charge":
        S.append("Dash toward the target cell, up to the range, until you are next to the first enemy hero in the way; other "
                 "units are passed. If units in the way keep you from a cell next to that hero, it is not hit. That hero: %s" % does)
    elif shape == "around":
        S.append("Every enemy unit within %s cells of you: %s" % (n(ab["radius"]), does))
    elif shape == "cone":
        S.append("Every enemy unit in a cone of %s degrees from you toward the target cell, up to the range and in line of "
                 "sight: %s" % (n(ab["angle"]), does))
    elif shape == "dash":
        S.append("Dash toward the target cell, up to the range")
        if "not_toward" in ab:
            S.append("Not toward the nearest enemy hero that your team sees within %s cells (toward_enemy): only sideways or "
                     "away from it" % n(ab["not_toward"]))
    elif shape == "blink":
        S.append("Blink to the target cell, which has to be a free floor cell that your team sees")
    elif shape == "leap":
        S.append("Dash to %s. The target: %s" % (beside, does))
    elif shape == "blink_to":
        S.append("Blink to %s, without the need of a line of sight. The target: %s" % (beside, does))
    elif shape == "bolt":
        S.append("A bolt flies from you through the target cell to the end of the range, %s milli-cells per tick. %s" % (
            n(ab["bolt_speed_mc"]), "The first enemy unit it meets: " + does if "pierce_loss_pct" not in ab else
            "Every enemy unit it meets: %s; %s%% less for every unit met before, but at least %s%%" % (
                does, n(ab["pierce_loss_pct"]), n(ab["pierce_floor_pct"]))))
    elif shape == "zone" and "delay_ticks" in ab:
        S.append("Field: after %s ticks, once, every enemy unit within %s cells of the target cell: %s" % (
            n(ab["delay_ticks"]), n(ab["radius"]), does))
    elif shape == "zone":
        S.append("Field for %s ticks: an enemy unit within %s cells of the target cell is slowed by %s%% while it is there" % (
            n(ab["zone_ticks"]), n(ab["radius"]), n(ab["effects"][0]["slow_pct"])))
    elif shape == "well":
        pull, hit = (", ".join(_effect(e, ab, "") for e in ab["effects"] if (e["type"] == "damage") == d) for d in (0, 1))
        S.append("Field: %s ticks later and then every %s ticks, %s times in all, every enemy unit within %s cells of the target "
                 "cell: %s; the last time also %s" % (n(ab["delay_ticks"]), n(ab["every_ticks"]), n(ab["pulses"]),
                                                      n(ab["radius"]), pull, hit))
    elif shape == "aura":
        S.append("%s times, at once and then every %s ticks, every hero of your team within %s cells of the target hero: %s. "
                 "It moves with the target hero and ends when that hero dies" % (
                     n(ab["pulses"]), n(ab["every_ticks"]), n(ab["radius"]), does))
    elif does:
        S.append("The target%s: %s" % (" (yourself or a hero of your team)" if ab["target"] == "ally" and not ab.get("others_only")
                                       else " (another hero of your team, anywhere)" if ab["target"] == "ally"
                                       else " (enemy hero)" if ab.get("heroes_only") else "", does))
    if ab.get("hits", 1) > 1:
        S.append("%s hits, one every %s ticks; each later one needs the target seen, in line of sight and within %s cells, and you "
                 "not stunned" % (n(ab["hits"]), n(ab["every_ticks"]), n(ab["later_range"])))
    if "channel_ticks" in ab:
        S.append("Then you channel for %s ticks and blink next to that hero. A stun, a silence, being moved or a new order ends "
                 "the channel, as does the death of that hero; the shield stays" % n(ab["channel_ticks"]))
    if ab.get("harmless"):
        S.append("It does not make your cell visible to the team of the target")
    if "below_pct" in ab:
        S.append("The target has to be an enemy hero below %s%% of its maximum hp (target_hp_too_high)" % n(ab["below_pct"]))
    S += [t for t in (_own(e, passive) for e in ab.get("own", [])) if t]
    if "shielded_range" in ab:
        S.append("While you have a shield its range is %s longer" % n(ab["shielded_range"]))
    if "return_ticks" in ab:
        S.append("Cast again, without a target, within %s ticks: blink back to the cell you came from, or next to it" % n(ab["return_ticks"]))
    if "kill_recast_ticks" in ab:
        S.append("If this damage kills the hero, you may cast it once more within %s ticks; that second use never gives "
                 "another" % n(ab["kill_recast_ticks"]))
    return ". ".join(S) + "."


def passive(p) -> str:
    t = {"crowd_temper": "+{plating} Plating and +{insulation} Insulation for each enemy hero that your team sees within {range} "
                         "cells of you, counting at most {max_heroes}.",
         "barbs": "A basic attack of an enemy hero that hits you deals {base} + {plating_pct}% of your Plating {damage_type} "
                  "damage to that hero, at most once per hero every {every_ticks} ticks. This damage sets off nothing.",
         "vigil": "+{plating} Plating and +{insulation} Insulation while another hero of your team within {range} cells is "
                  "below {below_pct}% of its maximum hp.",
         "abrasion": "Your basic attacks and hits of {also} take {plating} Plating from the hero they hit, up to {max_stacks} "
                     "times; every hit renews all of it for {ticks} ticks.",
         "frenzy": "A basic attack that hits gives +{tempo} Tempo, up to {max_stacks} times; every hit renews all of it for "
                   "{ticks} ticks. At {max_stacks} stacks also +{full_speed_mc} speed_mc.",
         "cut_off": "Your basic attack deals {base} + {force_pct}% of Force {damage_type} damage in addition to a hero that has "
                    "no other hero of its team within {range} cells; once per target every {cooldown_ticks} ticks. You are not "
                    "told beforehand whether somebody you cannot see is near.",
         "death_rhythm": "When you get the kill of a hero (not an assist), {refresh} is ready at once and the remaining "
                         "cooldown of {halve} is halved.",
         "momentum": "A basic attack that hits gives +{tempo} Tempo, up to {max_stacks} times; every hit renews all of it for "
                     "{ticks} ticks.",
         "tension": "An ability that damages a slowed hero gives +{flux} Flux after the damage, once per cast and up to "
                    "{max_stacks} times; each time all of it lasts {ticks} ticks from then.",
         "triage": "Restoring hp to another hero that is below {below_pct}% of its maximum hp gives you {mana} mana, at most "
                   "once every {every_ticks} ticks."}[p["id"]]
    return t.format(**{k: n(v) if isinstance(v, (int, float, list)) else v for k, v in p.items()})


def public(kit) -> dict:
    """A raw kit as agents get it: with a description of every ability in place of its data."""
    if not is_ranked(kit):
        return kit
    out = {k: v for k, v in kit.items() if k not in ("passive", "abilities")}
    out["passive"] = {"id": kit["passive"]["id"], "text": passive(kit["passive"])}
    out["abilities"] = [ab if ab.get("basic") else {
        **{k: ab[k] for k in KEEP if k in ab}, "text": ability(ab, kit["passive"])} for ab in kit["abilities"]]
    return out


# sentences of the general rules that these kits change: (old, new)
CHANGES = (
    ("- Kits list every ability with range, windup_ticks, lock_ticks, cooldown_ticks and effects.",
     "- Kits list every ability with range, windup_ticks, lock_ticks, cooldown_ticks and effects; those of heroes other than "
     "the basic attack have a text instead of effects (see HERO KITS)."),
    ("then stuns, then dashes.", "then stuns, roots, silences and slows, then dashes and blinks, then knocks and pulls."),
    ("shields do not stack, the larger one stays.",
     "shields of different abilities, users or effects add up, and damage uses up the one that ends first; the same ability "
     "of the same user replaces its earlier shield."),
    ("cleanse: removes stun and slow. parry: for its duration, abilities aimed at this unit have no effect and their user is "
     "stunned for stun_ticks; fields are not parried.",
     "root: the unit cannot walk, dash or blink, but can use everything else. silence: only basic attacks. slow: the "
     "strongest one counts. Of stuns, roots and silences the one that ends last counts. knock, pull: the unit is moved cell by "
     "cell in a straight line, all units at the same time, and stops before walls, structures and units; of several on one "
     "tick the longest counts, then that of the nearest user, and with different directions left it is not moved. "
     "blink: like a dash, but walls and units "
     "in between do not matter; if somebody is on the cell, you land next to it."),
    ("except dashes, which may be aimed at any cell and travel as far as their range allows.",
     "except dashes, cones and bolts, which may be aimed at any other cell. A dash ends at that cell or where its range "
     "ends; cones and bolts always reach as far as their range."),
    ("that tick + the ability's cooldown_ticks from its kit - the current tick",
     "that tick + the ability's cooldown_ticks at the rank it was used with (rank) - the current tick"),
)
MATCH_CHANGES = (
    ("cooldown of other abilities is multiplied by 100 / (100 + Recovery).",
     "cooldown of other abilities is multiplied by 100 / (100 + Recovery) and rounded to the nearest tick."),
    (" next_attack_damage of an ability does the same once, to your first basic attack that hits such a unit within ticks "
     "ticks after the ability starts.", ""),
)


def adapt(text, changes=CHANGES) -> str:
    for old, new in changes:
        if text.count(old) != 1:
            raise ValueError("the rules text no longer has: " + old)
        text = text.replace(old, new)
    return text


def section(ms) -> list:
    on, growth = ms.hk.on, ms.hk.on["spell_growth_pct"]
    basic, last = (", ".join(map(str, on[k])) for k in ("rank_levels", "ultimate_levels"))
    return ["", "MATCH: HERO KITS",
            "- A hero has a basic attack, a passive that always works, and the abilities q, w, e and r (slot). Those start at rank 0 "
            "and cannot be used until learned. A hero gets one skill point per level, the first at level 1. Ranks 1, 2 and 3 "
            "of q, w and e need level %s; those of r, the ultimate, level %s. Points can be kept." % (basic, last),
            "- level {ability}: spends one skill point for the next rank. Instant, the standing order stays, possible anywhere "
            "while alive. Rejections, which cost no point: no_skill_point, level_too_low, highest_rank, unknown_ability.",
            "- Three numbers separated by / (or a list of three) are the values at ranks 1, 2 and 3. A percentage of Force, Flux, "
            "bonus max hp or Plating is added to the number: Force, Flux and Plating as they are at that moment, bonus "
            "max hp is what items and bonuses add to the maximum hp of your level.",
            "- %s" % ("Damage of abilities other than the basic attack does not grow with the level, only with the rank." if not growth
                      else "The base number of damage of abilities other than the basic attack grows by %d%% per level." % growth),
            "- Only basic attacks damage towers, inhibitors and cores; abilities and what they or a passive add to a basic attack "
            "do not affect these. Abilities for allies can only be cast on heroes. An ability cast on a unit needs a line of "
            "sight unless its range is global or it has needs_los false; fields need none.",
            "- The numbers of a hit are fixed when the ability takes effect; for later hits, bolts, fields and pulses at the "
            "start. Damage in addition to a basic attack is a hit of its own and never critical.",
            "- A second use (cast again) is free, needs no mana and leaves the cooldown as it is. Later hits and second uses end "
            "with your death; fields, bolts and pulses around another hero stay. Bolts end before walls. Death also ends temporary effects, shields and stacks.",
            "- Using the same ability again renews its effect and does not add to it. A root or silence on you, or a lock, makes an "
            "order for an affected ability wait. If the conditions of an ability are no longer met when it could start, the "
            "order ends and nothing is spent. More rejections: not_learned, blocked_cell, cell_occupied, cell_not_visible, "
            "no_direction (your own cell), no_free_cell, target_hp_too_high, toward_enemy.",
            "- Your own team's heroes show ranks, skill_points, can_level (abilities for which level would be accepted), recast "
            "(ticks left for a second use) and shields (each with its ticks_left; shield is the sum). Every hero you see shows "
            "root and silence in ticks, marks (by whom, with which ability) and buffs, for enemies without ticks_left. The "
            "charges of an enemy's next attacks and ranks you have not seen in use are not listed, and plating and insulation of an enemy are shown "
            "without what the passives crowd_temper and vigil add. A bolt is "
            "listed in projectiles, with the last cell it can reach as target."]
