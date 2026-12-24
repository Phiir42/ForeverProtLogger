"""Shared state of PullInit, YourAttacks and EnemyActions when combined in Pull."""
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from abc import abstractmethod
    from collections import deque
    from collections.abc import Callable
    from random import Random

    from model.pull_items import ItemProc
    from model.pull_rules import Encounter, HealerState, Mob, OgreState, Setup, Spell

    class PullState:
        setup: Setup
        enc: Encounter
        policy: Callable | None
        now: float
        over: bool
        window: float
        block_samples: list[tuple[float, float]] | None
        a: dict
        c: dict
        t: dict
        spells: dict[str, Spell]
        mult: dict[str, float]
        taken_mult: float
        sp: float
        w_min: float
        w_max: float
        speed: float
        crit: float
        spell_crit: float
        block_value: float
        strike_ap: float
        crusader_hit: float
        creed: float
        ret_on: bool
        swap_due: float
        aura_swapped_at: float | None
        thorns: float
        grave_chance: float
        grave_ready: float
        refund: float
        refund_icd: float
        refund_ready: float
        resolve_ready: float

        rng_mob: list[Random]
        rng_behind: list[Random]
        rng_env: Random
        rng_white: Random
        rng_seal_hit: Random
        rng_judge: Random
        rng_strike: Random
        rng_hammer: Random
        rng_justice: Random
        rng_ground: list[Random]
        rng_extra: Random
        rng_heal: Random
        rng_grave: Random
        rng_talent: Random
        rng_exorcism: Random
        rng_wrath: Random
        rng_shock: Random
        rng_seal: Random
        rng_wisdom: Random
        rng_items: Random
        rng_thorns: Random
        rng_resolve: Random

        # One entry per enemy, indexed in encounter order.
        n: int
        mobs: tuple[Mob, ...]
        state: list[int]
        focus: int | None
        engaged: int
        attempt: list[int]
        tables: list[dict[str, float]]
        incoming: list[tuple]
        armor_out: list[float]
        hp: list[float | None]
        hp_t: list[float]
        group_at: list[float | None]
        party_paid: list[float]
        group_threat: list[float]
        tracks_risk: bool
        rate: list[float]
        item_rate: list[float]
        ver: list[int]
        threat: list[float]
        delay: list[float]
        kill_swung: list[bool]
        swing_at: list[float]
        swing_no: list[int]
        crus_end: list[float]
        light_end: list[float]
        wis_end: list[float]
        vind_end: list[float]
        stunned_until: list[float] | None
        turned: int | None
        repented: int | None
        group_from: float
        other_rate: float

        mana: float
        max_mana: float
        mana_min: float
        paid: float
        last_spend: float
        wrath_before: bool
        gcd_scale: float
        mana_gained: dict[str, float]
        wisdom_overflow: float
        ready: dict[str, float]
        casting: tuple | None
        cast_ver: int
        cast_end: float
        cast_pushes: int | None
        cast_length: float
        seal: str | None
        seal_end: float
        ground_spell: str
        ground_ticks: int
        ground_ver: int
        moving: bool
        swing_period: float
        swing_ready: float
        swing_waiting: bool
        swing_ver: int
        melee_from: float
        no_attack_end: float
        item_procs: tuple[ItemProc, ...]
        item_ready: list[float]
        summons: list
        rng_guardian: Random
        item_reductions: dict[int, tuple[float, float]] | None
        reck: int
        reck_ready: float
        veng_stacks: int
        veng_end: float
        shield_charges: int
        shield_end: float
        spell_block_end: float
        creed_end: float
        immune_end: float
        immune_physical: bool
        kept_end: float
        kept_share: float
        priest_pool: float
        priest_end: float
        bulwark_pool: float
        bulwark_end: float
        lf_pool: float
        incoming_pct: float
        move_time: float
        extra_attack: float
        item_heal: float
        item_absorb: float
        item_bank: float
        cursed_eye: float
        lf_end: float
        health: float | None
        max_hp: float
        health_min: float | None
        lowest_share: float | None
        died_at: float | None
        ogre: OgreState | None
        healer: HealerState | None
        recent: deque[tuple[float, float]]
        recent_sum: float
        burst: float
        dmg: dict[str, float]
        thr: dict[str, float]
        early: float
        taken: dict[str, float]
        healing: dict[str, float]
        counts: dict[str, float]
        by_mob: list[dict[str, float]]
        issues: list[tuple]
        deaths: list[tuple[float, int, bool]]
        casts: list[tuple[float, str]]

        @abstractmethod
        def schedule(self, when: float, kind: int, arg: object) -> None: ...
        @abstractmethod
        def _mana_delay(self, price: float) -> float: ...
        @abstractmethod
        def _plan_movement(self) -> None: ...
        @abstractmethod
        def _set_fury(self, active: bool) -> None: ...
        @abstractmethod
        def fleeing(self, i: int) -> bool: ...
        @abstractmethod
        def seal_up(self, name: str) -> bool: ...
        @abstractmethod
        def _group(self, i: int, to: float) -> None: ...
        @abstractmethod
        def _set_rates(self) -> None: ...
        @abstractmethod
        def _schedule_death(self, i: int) -> None: ...
        @abstractmethod
        def _next_mob_swing(self, i: int, when: float) -> None: ...
        @abstractmethod
        def _gone(self, i: int, died: bool) -> None: ...
        @abstractmethod
        def _self_heal(self, name: str, amount: float, crit: bool = True) -> None: ...
        @abstractmethod
        def _deal(self, i: int, amount: float, source: str, when: float | None = None) -> None: ...
        @abstractmethod
        def _bonus(self, i: int) -> float: ...
        @abstractmethod
        def _swing(self) -> None: ...
        @abstractmethod
        def _hasten_me(self) -> None: ...
        @abstractmethod
        def _items(self, i: int, trigger: str) -> None: ...
        @abstractmethod
        def _summon(self, guardian: object, i: int) -> None: ...
else:
    PullState = object
