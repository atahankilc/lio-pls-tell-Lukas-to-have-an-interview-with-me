# How we show the value of the work, beyond money

_Sat 12 Dec 2026. Research by a Claude Code subagent (web sources below), measurements by the main session on
the live company (`company_v2`). Aggregates only; no portal data._

## Why not money alone

- Finance does not trust procurement's money figures. In a survey of 100+ CFOs, only 29 % of large companies
  were highly confident that claimed procurement savings reach the P&L (CFO Leadership / Fine Tune).
- Cost avoidance has no ledger entry, so finance discounts it.
- Our "money closed" figure was an order value or a contract difference, counted when a case closed. It is
  not money saved, and a procurement leader would see that at once.
- Our cases are mostly supply assurance (late lines, short receipts, shortages), not sourcing savings. The
  literature puts that work in **effectiveness** (did supply hold, was quality right) and **efficiency**
  (what it took), not in savings. Many firms measure effectiveness only and track no efficiency figure at
  all (van Weele via Twente thesis; Caniato et al.).

## The vocabulary automotive buyers already use

Odette/AIAG LK03 v2.01, *KPIs for Automotive SCM* (2020), the joint recommendation of the European and
US automotive bodies. It has two parts:

- **Delivery accuracy.** Each part number in each period is measured on quantity and time, against the last
  valid call-off. The measuring point depends on the Incoterm.
- **A deviation catalog.** Its groups include *production disruption* (schedule change, incomplete units,
  line stop) and *supplier cooperation*: responsiveness, problem notification ("notifying the customer of
  problems in advance, allowing more reaction time"), reliability and flexibility.

The scorecard is out of 100 points and issued monthly. These terms map almost one to one onto how our cases
work.

## The scorecard

Seven measures. The first six come from our own logs; the seventh needs one input from the customer.

| # | Measure | From our logs | Baseline a buyer would accept |
|---|---|---|---|
| 1 | **Warning lead time**: how early a problem is flagged before it bites | median(need or deadline date − case opened) | When the buyer first acted on similar past issues (first mail or ERP change). Better: rerun the detectors on old snapshots. |
| 2 | **Detection precision** (and misses) | real closes ÷ closed detector cases; issues found later that no case covered | A sample graded by humans (the Langfuse eval story) |
| 3 | **Time to resolution**, with its parts | opened → first supplier mail → supplier reply → decision request → decision → close | The customer's own history; no public benchmark exists |
| 4 | **Supplier responsiveness** (Odette "cooperation") | share of supplier asks answered, median reply time, per supplier | The same while humans chased, if mail history exists |
| 5 | **Outcome mix with evidence** | closes by kind: supplier evidence / our position enforced with notice / accepted / no action; share closed with proof | 100 % with proof is the target; report the gaps |
| 6 | **Buyer effort per case** | human touches (decisions, replies) per case × minutes per touch; model cost per case | Buyer minutes per exception today: a short time study or an interview |
| 7 | **Disruption avoided, risk-adjusted** | Σ P(stop without us) × hours at risk × cost per hour, plus premium freight avoided (quote − normal) | Cost per hour from the contract's line-stop clause or the plant's figures, shown as a range, apart from savings and from system cost |

The ROI claim that holds best needs no assumptions about line stops: **buyer time freed per euro of model
spend** (measure 6 against model cost).

## Measured now (live company, Sat 12 Dec, about 17:20 CET)

| # | Result | Read with care |
|---|---|---|
| 1 | 31 cases had a future need date when opened: median **17.6 days** of warning. 8 more were already overdue when found. | No baseline yet: we do not know when Acme's buyers would have noticed. |
| 2 | Detector cases closed: 8 real, 5 invalid, 9 duplicates of a case an agent had already opened. Agents' own cases: 6 real, 1 duplicate. | The detectors are judged by our agents, not by Acme. The developer-side benchmark recall is 0.60. |
| 3 | 14 real closes: median **7.1 h** from open to close (p90 15.2 h). Decision latency median **4.8 min** (n=66). | The counterparts are simulated and answer in minutes at any hour. Real people will be far slower, so this shows the system's own speed, not a forecast. |
| 4 | 100 of 127 supplier asks answered; median reply **3.4 min**. | Simulated suppliers, so the same caveat as 3. |
| 5 | Of 14 real closes: 10 decision + notice (our position enforced), 2 decision only, 2 older closes under the earlier, looser rule. None yet closed on the supplier's own confirmation. | Since D-047, "expedited" and other supplier outcomes need the supplier's evidence, so this column now means what it says. |
| 6 | **2.1** human mails per closed case; model spend **USD 25 for 73 cases** (≈ USD 0.34 per case, ≈ USD 1.8 per real close). | Minutes per touch unknown: it needs Acme's estimate. |
| 7 | Not computed. No line-stop rate or premium-freight figure appears in Acme's documents. | Ask Acme (open question). |

## What this means for the product

1. **Build the scorecard into the product.** An endpoint (`GET /api/runtime/scorecard`) and a panel that
   replaces "money closed" as the headline. Keep money per case, labelled for what it is: order value at
   stake, or a contract difference enforced.
2. **Ask Acme for two baselines**: minutes a buyer spends on one supplier exception today, and the line-stop
   cost or chargeback rate in their customer contracts. One mail, logged in `docs/interviews/`.
3. **Rerun the detectors on older snapshots** to measure warning lead time against when humans acted (needs
   the sync history).
4. Report every figure with its caveat, as above. Honest numbers are the "taste" criterion.

## Sources

- Odette/AIAG, LK03 v2.01 KPIs for Automotive SCM (2020): https://www.odette.org/uploads/resources/document/LK03_v2.01-KPIs-for-Automotive-SCM.pdf
- Deloitte, The hidden cost of supplier performance: https://www.deloitte.com/cz-sk/en/Industries/automotive/blogs/the-hidden-cost-of-supplier-performance.html
- APQC via SCMR, procurement efficiency: https://www.scmr.com/article/how-efficient-is-your-procurement-process
- APQC measures (PO cycle time, supplier on-time delivery): https://www.apqc.org/resources/benchmarking/open-standards-benchmarking/measures/average-days-issue-purchase-order
- Hackett via ISM, cost of procurement as % of spend: https://ismworld.org/supply-management-news-and-reports/news-publications/inside-supply-management-magazine/blog/2018-05/the-monthly-metric-cost-of-procurement-as-a-percentage-of-spend
- CFO Leadership / Fine Tune CFO survey: https://cfoleadership.com/?p=105853
- Gartner data via SCMR: https://www.scmr.com/article/four-ways-to-escape-procurements-pricing-paradox/news
- Caniato et al., Purchasing performance management systems: https://re.public.polimi.it/bitstream/11311/821728/3/Purchasing%20performance%20management%20systems%20-%20An%20empirical%20investigation_11311-821728_Caniato.pdf
- Univ. of Twente thesis (effectiveness vs efficiency): https://essay.utwente.nl/fileshare/file/81939/Van%20den%20Brink_BA_BMS.pdf
- Automotive Logistics, premium freight: https://www.automotivelogistics.media/restoring-order-to-deliveries/7886.article

The following could not be checked against a primary source and are not used: the "50–70 % avoidance
discount", the tactical-workload shares from a Procurious survey, and vendor line-stop cost figures
(USD 10k–100k per hour). No credible public benchmark exists for time to resolve a supplier delivery issue
or for buyer minutes per exception; those baselines must come from the customer.
