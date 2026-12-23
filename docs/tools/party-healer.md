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
the pull. The fit supplies direct heals and Renew. Prayer of Mending is omitted.

The [passive heal check](../../tools/party_returns.py) keeps a [Touch of the Grave](../facts.md)
self-heal only if its own hit lands. It pairs one hit with one heal from the same player and
spell ID up to 25 milliseconds later. A hit on an enemy can differ from the heal in amount.
Self-damage must precede the heal in log order and match the effective healing. The trial
without healer attacks still includes those self-hits and their returns.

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
The usual direct heal and Renew cost their fitted shares of the opening mana pool, rounded to mana points.
A cast must have enough mana to start. The healer pays once at success. Death of the healer or
its target before completion cancels payment.

## When can the healer afford a smaller heal?

When the usual direct heal costs too much, the healer can repeat a [cheaper direct
heal](../../tools/party_ranks.py) already completed in this pull. It takes the cost, time to cast and
healing before overheal from the same example. It uses the highest affordable listed price and the
latest example at that price. This is an estimate of how the healer chooses a rank when low on mana.

The cast needs a start, a success with readable cost and mana, and one matching noncritical direct heal.
The caster, spell and target must agree. Only Lesser Heal, Heal, Greater Heal and Flash Heal qualify.
The mana cap must equal the opening cap. Without a qualifying earlier cast the healer can still use Renew
if eligible. An earlier cast does not grant another opportunity to heal or reset the global cooldown.

## How much mana comes back?

Both trials estimate gains from the same readings. A successful cast shows mana before it is paid.
If that reading was 900, the spell cost 100 and the next reading was 850, the healer recovered 50.
The balance alone shows a loss of 50.

To estimate the debit the replay uses the largest drop after that healer cast the same spell ID
at the same listed price in this pull. The drop cannot exceed the listed cost. This assumes the
price stayed constant and gives a lower bound on that assumption. A discount can otherwise look
like regeneration. The model credits a gain only at the later reading. It requires the same opening
mana cap on both readings and uses only the visible increase if a drain, another payment or tied
readings leave the debit uncertain. A repeated balance supplies no evidence of a gain.

The simulation caps each increase at the space left in that trial's mana pool.
A gain visible on a success can pay for that spell. A later reading
at that timestamp cannot fund it. Recovery stops at death, the last kill or the end of the recorded
window, whichever comes first.

Dark Sacrifice trades health for mana. A tick requires the preceding successful cast by that
player with the same spell ID. If the healer skips the cast, the replay removes the tick's share
of the estimated gain, up to the recorded mana less overflow. Any other gain remains available.
The replay estimates health spent from consecutive live readings with the same maximum.
It skips the payment when a hit or heal shares the timestamp or the prior balance is unknown.
Spending health lowers the player's minimum without adding incoming damage. The replay assumes
that paying the remaining health kills the player.

The simulation never resets its balance to a later reading. It assumes other gains are available
with different casts and does not estimate regeneration during extra time.
