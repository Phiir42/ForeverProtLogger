# Healer casts in the party simulation

The [party simulation](party-sim.md) uses one healer clock and one mana balance per trial when it can
identify a healer with a mana reading. The [cast schedule](../../tools/party_healer.py) keeps the
healer's offensive spells and utility casts, including dispels. The model charges for utility without
simulating what a dispel removes. The trial that omits healer attacks still keeps utility casts.

## Which actions can happen together?

A successful cast with a matching start occupies the healer until success. A start has to name the
same spell ID, with no intervening start, failure or success. The match uses the
[healer fit's](../../pipeline/healer_observations.py) 4.5 second limit. The simulation treats a success
without a start as an instant cast and uses the 1.5 second Renew global cooldown. Both rules are
estimates. A cast that started before the pull can look instant. A start without a success gives
no reliable end time, so an interrupted attempt takes no time in this model.

At one timestamp incoming damage resolves first. The healer settles finishing casts before attempting
another recorded cast. New recorded casts have priority over starting a generated heal on that timestamp.
A cast that starts while the healer is busy is lost even if it would have landed after the healer became
free. Melee swings pause during a cast. A global cooldown by itself leaves melee available.

Each ranged hit or miss consumes one shot of the same spell ID at that enemy. The model assumes
shots arrive in launch order. A periodic tick follows the most recent matching success in log order,
even when the healer refreshes the spell at the same timestamp. Direct spell effects prefer a
matching cast on that enemy or one without an enemy target. Several area hits can also match one
success at their timestamp. These rules estimate which cast caused each effect because the log
lacks an identifier for each cast. Every linked effect needs a successful
cast in that trial. Delayed impacts and periodic ticks can land during a heal. They use no additional
time or mana. Unlinked spell effects stay in the attack trial because they can be passive or come
from a cast before the pull.

Generated healing replaces the healer's recorded heals and their costs. The simulation recognizes
healing spell names from this pull and the priests' usual heals even when the first tick lies beyond
the pull. The exception is [Touch of the Grave](../facts.md). Its self-heal needs matching damage
from the healer on the same timestamp. The fit supplies direct heals and Renew. Prayer of Mending
is omitted.

## What does mana spent include?

Both the recorded and modeled columns use the caster's own mana cost field for retained casts.
The [mana audit](../../pipeline/mana_order.py) identifies a drop to the next reading within 0.1 seconds,
with the same mana cap and no intervening payment or resource event. With at least two such drops
for that healer, spell ID and listed cost in this pull, both columns use their median. This follows
the [mana comparison](../../pipeline/mana_error.py) for an exact match. Discounts on other spells
do not establish this spell's cost.

The recorded total includes all successful casts. An unreadable cost makes that total unknown.
The modeled total includes successful attacks, utility and generated heals. A retained cast with
unknown cost takes time and raises the unknown-cost count. Its debit is absent from the estimate.
Direct heals and Renew cost their fitted shares of the opening mana pool, rounded to mana points.
A cast must have enough mana to start. The healer pays once at success. Death of the healer or
its target before completion cancels payment.

## How much mana comes back?

Both trials receive the positive differences between consecutive healer mana readings at the later
reading. Both readings must have the opening mana cap. The simulation caps each increase at the space
left in that trial's mana pool. A gain visible on a success can pay for that spell. A later reading
at that timestamp cannot fund it. Recovery stops at death, the last kill or the end of the recorded
window, whichever comes first.

This estimates a lower bound on gains in the log. Spending between readings can hide recovery.
The simulation never resets its balance to a later reading. It assumes the same gains are available
with different casts and does not estimate regeneration during extra time.
