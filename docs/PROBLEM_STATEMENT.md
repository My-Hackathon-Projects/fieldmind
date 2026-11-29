# Problem statement

## The problem

Every drilling rig writes a daily drilling report, hour by hour, in free text. Over the years these
reports collect a company's hardest-won operational knowledge: every time the pipe got stuck, the
well lost drilling fluid into the rock (lost circulation), or formation fluid flowed into the well
(a kick), and what the crew did next. Such reports are seldom made public: when Equinor published
the full Volve field dataset in 2018, it called the release the first time all subsurface and
production data from a field on the Norwegian continental shelf was disclosed.[^volve]

That knowledge is hard to use when it matters:

- **It is written in shorthand.** "POOH" (pull out of hole), "50 MT overpull" (metric tonnes),
  "worked string free": each crew, contractor and decade writes the same event in different words,
  often in capitals. A keyword search for "stuck pipe" misses "unable to pull above 3558 m".
- **It is scattered.** The lesson from one well sits in a report from another well, years earlier,
  written by a different crew.
- **It is confidential, and the rig is often poorly connected.** Reports name wells, depths,
  formations and failures that operators treat as commercially sensitive. Sending them to a cloud
  artificial intelligence (AI) service needs approvals many companies will not give, and a rig at
  sea or a remote land site may have little or no internet when the crew needs an answer.

## Who has this problem

- **Drillers and assistant drillers** on the rig floor, who log the work and meet the trouble first.
- **Toolpushers and rig managers**, who review the reports and hand the well over between shifts.
- **Drilling engineers and superintendents** onshore, who plan the next well from the last ones.
- **Operators and drilling contractors**, who own years of reports and pay for repeated trouble.
- **Geothermal drillers**, who drill hard, hot, fractured rock where lost circulation is the most
  expensive routine problem.[^saleh]

## Why current tools fall short

| Approach | Where it falls short |
| --- | --- |
| Keyword search over report archives | Misses shorthand, misspellings and the many ways crews describe one event; returns lines without what happened next |
| Cloud large language models | Need the reports to leave the company and an internet connection on the rig; the large models we compared also labelled the crews' entries less accurately than our small trained model (see "Our approach") |
| Manual review by engineers | Slow and after the fact; depends on who remembers which well had the problem |
| Rig sensors and real-time monitoring | Measure the well, but do not connect a new problem with the written record of how a similar one was handled |

## Why it matters: the cost of trouble time

Each figure is from the source in its footnote. Industry estimates are marked as such. Definitions
differ between sources (Havtil and the US regulator count different kinds of well control event),
so the figures show scale and should not be compared with each other.

- **Rig time is expensive.** Transocean's estimated average contract dayrate for the second quarter
  of 2026 was about 455,000 US dollars a day for its ultra-deepwater drillships and 447,000 US
  dollars a day for its harsh-environment semisubmersibles; its Equinor contracts in Norway ran at
  401,000 to 503,000 US dollars a day.[^rig] The dayrate pays for the rig only.
- **About a fifth of well construction time is lost.** Maersk Drilling, writing in the magazine of
  the International Association of Drilling Contractors in 2018, put non-productive time at about
  20% of total well construction time, with rig downtime itself at 2% to 3%; the rest comes from
  well and operational problems.[^npt] This is one contractor's estimate.
- **Stuck pipe is costly and common.** A 1991 industry review estimated that stuck pipe cost the
  oil industry 200 to 500 million US dollars a year and occurred in 15% of wells.[^stuck] This is an
  old industry estimate; we found no newer industry-wide figure we could verify.
- **Lost circulation is costly.** A 2025 summary of Society of Petroleum Engineers paper 219656 puts
  its cost at about 1 billion US dollars a year (an industry estimate).[^lc] Operators often add 10%
  to 20% to drilling budgets in anticipation of time lost to it.[^lcbudget] In geothermal drilling it
  averages about 10% of total well costs in mature fields and often more than 20% in exploration
  wells.[^saleh]
- **Kicks keep happening.** The Norwegian Ocean Industry Authority (Havtil) counted on average 13.9
  well control incidents a year on the Norwegian continental shelf from 2015 to 2024, with no
  significant reduction over the decade.[^havtil] A 2026 article citing Havtil reports that 15 well
  control incidents there led to 35 days of non-productive time in the year before, and that 71% of
  incidents from 2013 to 2022 were linked to wrong or too-low pore-pressure estimates.[^jpt] The US
  Bureau of Safety and Environmental Enforcement recorded 0 to 5 loss of well control incidents a
  year on the US Outer Continental Shelf from 2018 to 2025.[^bsee]
- **The industry already learns from written incident reports.** The International Association of
  Oil and Gas Producers reviewed 172 well control incident reports submitted by its members through
  2019 to find common lessons.[^iogp] The same kind of lesson sits, unreviewed, in every company's
  own daily reports.

## Our approach

FieldMind brings a company's own drilling reports to the crew, with no cloud and no internet.

- Two small classifiers (Qwen3-0.6B, 0.6 billion parameters, trained with distil labs on the crews'
  own labels in Equinor's Volve reports) label each new report entry with its activity and whether
  it belongs to a problem. They run on a laptop and in the phone's browser.
- An alert combines the problem model with a list of safety terms (stuck pipe, losses, kicks,
  overpull with a tonnage) and always shows its reason.
- "What fixed it last time" quotes the most similar past crew-flagged incidents and what their
  reports logged next. Ask Travis answers questions from past reports with numbered citations, or says the
  reports do not cover the question. Hidden problems lists past entries the crew logged as OK that
  FieldMind flags.
- Voice in and out. Nothing leaves the laptop and the phone.

The test wells were never trained on. On the 2,638 test-well entries that informed no modelling
choice, training lifts activity accuracy from 0.331 to 0.605 and the problem Matthews correlation
coefficient (MCC: 0 for a random or constant guess, 1 for perfect) from 0.014 to 0.395. The other
400 test-well entries are the only rows the cloud models were scored on; they also guided the
choice of teacher prompt, synthetic top-up and model size, so their figures are optimistic. On
them the student scores 0.655 activity accuracy against 0.520 for the best cloud model, GPT-6.1
Terra, and 0.505 for its teacher. Method and intervals: [Dataset and models](DATASET_AND_MODELS.md).

FieldMind helps crews find and reuse what earlier crews learned. It does not replace well control
procedures, rig instrumentation or the judgement of the people on the rig, and it does not prevent
incidents on its own.

Report wording quoted on this page comes from the Volve reports: Volve data © Equinor and the Volve
licence partners, Equinor Open Data Licence.

[^volve]: Equinor, "Disclosing all Volve data", 14 June 2018. https://www.equinor.com/news/archive/14jun2018-disclosing-volve-data
[^saleh]: Saleh, Teodoriu, Ezeakacha and Salehi, "Geothermal Drilling: A Review of Drilling Challenges with Mud Design and Lost Circulation Problem", Proceedings, 45th Workshop on Geothermal Reservoir Engineering, Stanford University, 2020. https://pangea.stanford.edu/ERE/db/GeoConf/papers/SGW/2020/Saleh.pdf
[^rig]: Transocean, Fleet Status Report, updated 4 May 2026 (estimated average contract dayrates for the second quarter of 2026; Transocean Spitsbergen, Enabler and Encourage contracts). https://www.deepwater.com/documents/FleetStatusReport/2026/May%202026%20Fleet%20Status%20Report.pdf
[^npt]: Sorensen, Andresen and Odgaard (Maersk Drilling), "Maersk looks beyond traditional rig downtime scope, adopts data-based approach to reduce operator NPT", Drilling Contractor, International Association of Drilling Contractors, 26 June 2018. https://drillingcontractor.org/maersk-looks-beyond-traditional-rig-downtime-scope-adopts-data-based-approach-to-reduce-operator-npt-47432
[^stuck]: Bailey and others, "Stuck pipe: causes, detection and prevention", Oilfield Review 3, no. 4, 1991 (abstract in the US Office of Scientific and Technical Information database). https://www.osti.gov/etdeweb/biblio/5143391
[^lc]: Journal of Petroleum Technology, "Self-degradable lost circulation material cures dynamic losses in highly fractured section", 1 November 2025, summarising Society of Petroleum Engineers paper 219656. https://jpt.spe.org/self-degradable-lost-circulation-material-cures-dynamic-losses-in-highly-fractured-section-restricted
[^lcbudget]: Baggini Almagro, Frates, Garand and Meyer, "Sealing Fractures: Advances in Lost Circulation Control Treatments", Oilfield Review 26, no. 3, Autumn 2014. https://www.slb.com/-/media/files/oilfield-review/1-sealing-english
[^havtil]: Havtil (Nygaard and Sognnes), "Incident statistics and focus: reduction of well control risk", presentation, file dated April 2025. https://www.havtil.no/contentassets/82ebc4b482a4432a9c17e1d9f13566a2/well-control-incidents-and-main-focus-havtil.pdf
[^jpt]: Pallanich, "Study highlights link between pore pressure uncertainty and well control incidents", Journal of Petroleum Technology, 8 July 2026. https://jpt.spe.org/study-highlights-link-between-pore-pressure-uncertainty-and-well-control-incidents
[^bsee]: US Bureau of Safety and Environmental Enforcement, Offshore Incident Statistics, "Loss of Well Control" row, calendar years 2018 to 2025, read 29 November 2026. https://www.bsee.gov/stats-facts/offshore-incident-statistics
[^iogp]: International Association of Oil and Gas Producers, "Review of Well Control Incidents" information sheet (full study: Report 637R), 26 August 2021. https://idms.iogp.org/Documents/1069
