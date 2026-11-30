# German E-Akte tenders reward integration, not features

German public buyers in 2023–2026 rarely ask an E-Akte system to be clever. They ask it to fit in. In every detailed state-level system tender found, and in almost every municipal notice, the requirements that recur are the same: an OK-EVA-style Schriftgut core (Aktenplan, Akte–Vorgang–Dokument, Aktenzeichen, revision-safe versioning, retention and Aussonderung), workflow and approval routing, role and object rights, and migration from the legacy system. Above all they ask for **integration**: CMIS/REST interfaces to Fachverfahren, ERP and workflow systems, xdomea exchange with archives, SSO against the authority's directory, and Office and openDesk integration. Next come capabilities that decide eligibility for the big state contracts: multi-tenancy with strict separation (≥25 tenants in NRW), independent proof of accessibility (BITV 2.0 / EN 301 549, which federal guidance recommends as a knock-out), and on-prem Linux operation at 99.9 % availability with a Kubernetes roadmap. OG Doc already covers the Schriftgut core, workflow, retention, e-invoice intake, SBOM and CVE tooling better than most first-version products. Its gaps sit almost exactly where buyers concentrate. Migration from other vendors' systems is unclear or absent, in-installation multi-tenancy was declined by design, the xdomea Aussonderung dialogue covers only message 0503, there is no SAML and no directory sync, CMIS is a subset, there is no ERP connector, and accessibility cannot be evidenced. The hardest barriers are not software problems at all. Five of six state/federal procedures make **recent, productive public-sector E-Akte references** mandatory, and four demand liability insurance of €2–10 m. So the first build items should be the ones that turn a pilot customer into a citable reference (migration, SSO, accessibility, xdomea completion). Multi-tenancy is the one large architectural decision that gates the state frameworks.

## The evidence is notice-level: indicative, not statistical

The report rests on six research notes compiled on 30 November 2026. Their evidence is uneven, and every frequency below should be read with that in mind.

**German federal and state (Länder) tenders.** Ten procedures from 2023–2026 were identified. Only four are system procurements whose requirements were publicly summarised:

- T1, the NRW state E-Akte for about 90,000 users in about 250 authorities
- T2, the Dataport "Rahmenvertrag E-Akte"
- T3, the Baden-Württemberg multi-Land BAföG E-Akte (delivered as SaaS)
- T5, a Hessian state agency's DMS with ERP integration

The other six buy services around an installed E-Akte: the Bundesagentur für Arbeit managed service, HZD training and support, LDI Rheinland-Pfalz staffing, BMWE support, and justice operations. Requirement detail comes almost entirely from **tender-aggregator summaries** ([tendigo NRW](https://tendigo.de/ausschreibung/e-akte-d1f04d8ac1), [beschaffungsmarkt-office NRW](https://www.beschaffungsmarkt-office.de/oeffentliche_ausschreibung_vobvol_details_40219_Duesseldorf_E_Akte_3184402.html), [tendigo Dataport](https://tendigo.de/ausschreibung/rahmenvertrag-e-akte-9a1fd6f1eb), [tendigo BAföG](https://tendigo.de/ausschreibung/zentrales-elektronisches-akten-und-dokumentenmanagementsyste-58f8bfac42), [tendigo Hessen Agentur](https://tendigo.de/ausschreibung/implementierung-betrieb-und-weiterentwicklung-eines-dokument-cf1a866a56)), not from the Leistungsbeschreibungen. The Leistungsbeschreibungen and the criteria annexes (e.g. NRW and BW "Anlage 7", Dataport's Kriterienkatalog) sat behind portal logins (evergabe-online, DTVP, vergabe.nrw, HAD) or were not yet published. No new federal Basisdienst tender was found.

**Municipalities and other sub-state bodies.** The base is a systematic TED API query (buyer country DEU, from 2023):

| Step | Count |
|---|---|
| Unique notices returned by the query | 1,633 |
| Notices with DMS-relevant titles from sub-state buyers | 178 |
| Notices downloaded and text-extracted | 140 |
| Procedures these group into | about 71 |
| of which competitive new-system procedures by Kommunen, Landkreise and Zweckverbände | about 25 |
| of which procedures by Körperschaften (universities, chambers, a university hospital, social-insurance IT) | about 10 |
| of which direct awards or continuations | about 20 |
| of which scanning/digitisation procedures | about 10 |

Functional frequencies for this segment are counts of explicit mentions in **notice texts** across about 45 procedures. Notices are short, so these counts systematically undercount anything that lives only in the unpublished Anforderungskatalog. Sub-threshold (UVgO) tenders of small Gemeinden are missing.

**Europe outside Germany.** Primary documents could be read for Olten (CH), Geertruidenberg (NL), the Finnish Prime Minister's Office, and a Diputación de Alicante framework (ES), plus a summary of a Norwegian Noark 5 SaaS tender. That gives n≈5. No 2023–2026 Austrian Land or municipal ELAK tender could be read. Austrian federal ELAK is supplied in-house by the federal IT centre, and Poland offers a free state platform.

**Catalogues and law.** Reference catalogues and legal frameworks (OK-EVA, E-Akte Bund, xdomea 4.0.0, the BSI TRs, BFIT-Bund accessibility text modules, EVB-IT 2026, UfAB 2018) were read from primary or official sources wherever possible. The OK-EVA Baustein PDFs were bot-blocked and are known only from search extracts.

**OG Doc baseline.** The OG Doc status for each capability comes from a repository inventory at product version 1.0.1 (last completed session P103-S4). It uses the inventory's status vocabulary: built & live-verified, built, built but environment-blocked (verified only against mocks or emulators), scoped, planned, declined/deferred, absent, unclear.

Throughout the report, bidder and product names are deliberately omitted. Where a capability is known only from an external reference input, it is described as "common in mature commercial DMS".

## Buyers purchase ecosystems through few, large, long contracts

**Service tenders outnumber system tenders at state level.** Six of the ten federal/state procedures buy services around an installed E-Akte rather than a new system. Examples are the Bundesagentur für Arbeit's "Managed Service E-AKTE 2027" (about 120,000 accounts, about 1.52 m documents a day, more than 130 interface partners), HZD's 280 training days for "DMS 4.0", and a BMWE support award ([tendigo BA](https://tendigo.de/ausschreibung/managed-service-e-akte-2027-46c71665c0); [tendigo HZD training](https://tendigo.de/ausschreibung/durchfuehrung-von-schulungsleistungen-fuer-das-dokumentenman-f6af74dbbf)).

The system tenders that do appear are **second-generation replacements**:

- NRW replaces a system chosen in 2017.
- Mecklenburg-Vorpommern replaced its first generation in 2021 after the previous operator ended support ([digitalesmv](https://www.digitalesmv.de/digitale-verwaltung/neuigkeiten/landesverwaltung-bekommt-neue-elektronische-akte)).
- Hessen is migrating to "DMS 4.0" ([HZD](https://hzd.hessen.de/Themen-A-Z/e-akte?page=1)).

Demand is bundled through **state IT providers** (Dataport, HZD, LDI, ITZBund) as frameworks with authority licences plus call-off service days. Dataport's framework, for example, covers 36 authority licences, 10,000 individual licences, up to 89,000 uses, 1,400 PT consulting, 1,100 PT development and 60,000 e-learning units. The notice states explicitly that it is "ausdrücklich nicht für kleine und mittlere Unternehmen geeignet" ([tendigo Dataport](https://tendigo.de/ausschreibung/rahmenvertrag-e-akte-9a1fd6f1eb)). Justice e-files are built in Länder alliances rather than bought on the market. The federal Basisdienst E-Akte Bund, contracted in 2016 under a Mantelvertrag with framework call-offs, now serves more than half of federal authorities ([BVA](https://www.bva.bund.de/DE/Das-BVA/Digitalisierung/E-Akte/e-akte_node.html); [Mantelvertrag](https://media.frag-den-staat.de/files/foi/546996/20201109_20181212_Mantelvertrag_Gezeichnet_FINAL_markiert_AL.pdf)).

**Municipal demand is steadier and more open, but competition is thin and lock-in high.** Published user counts range from about 150 workplaces (Blankenburg) through 800 rental licences (Nordwestmecklenburg) to 6,000 users by 2030 (Mannheim) ([TED 198999-2025](https://ted.europa.eu/de/notice/198999-2025/pdf); [TED 694670-2025](https://ted.europa.eu/de/notice/694670-2025/pdf); [TED 581200-2025](https://ted.europa.eu/de/notice/581200-2025/pdf)). Many awards drew one to four offers; one offer was received in Tettnang, Dippoldiswalde, Nordwestmecklenburg and Steinburg. About 20 direct awards justify themselves with migration cost. Universität Rostock argued that a switch would require "Migration sämtlicher Bestandsdaten, die Re-Integration in bestehende Fachverfahren … umfangreiche Schulungen" ([TED 555265-2025](https://ted.europa.eu/de/notice/555265-2025/pdf)). **Shared procurement** recurs and implies multi-organisation operation:

- Zweckverband eGo-Saar, a joint procurement for its member municipalities
- the KID Magdeburg framework, already rolled out at 25 KITU members
- KommWis, maintaining a state-wide perpetual "Kommunallizenz" (est. €12.23 m)
- IKT-Ost, 2,600 named users for two Landkreise, a city and the AöR itself
- IHK GDi, a framework for all 79 IHKs

([TED 719234-2023](https://ted.europa.eu/de/notice/719234-2023/pdf); [TED 517494-2024](https://ted.europa.eu/de/notice/517494-2024/pdf); [TED 44925-2026](https://ted.europa.eu/de/notice/44925-2026/pdf); [TED 774537-2026](https://ted.europa.eu/de/notice/774537-2026/pdf)).

**On-prem still dominates state core administration; SaaS is rising from the edges.**

- **State level:** NRW wants on-prem operation in state infrastructure, "with no internet connection and no loss of core function", VMs now and Kubernetes later, and private-cloud capability within three years. Dataport runs on Linux in its twin data centre. Only the multi-Land BAföG service is SaaS.
- **Municipal level:** the split is roughly even. Tettnang, Wiesbaden, Stadthagen ("kein Mietmodell … keine Cloud-Lösung") and the perpetual-licence buyers stay on-prem. Dillenburg ("als Cloud-Lösung", 2025) and Vaterstetten (SaaS, 2026) went to the cloud ([TED 586028-2026](https://ted.europa.eu/de/notice/586028-2026/pdf); [TED 609492-2025](https://ted.europa.eu/de/notice/609492-2025/pdf); [TED 692350-2026](https://ted.europa.eu/de/notice/692350-2026/pdf)).
- **Dual-mode:** IHK GDi makes it a hard requirement. The product must run fully as SaaS in an ISO 27001-certified German environment, *and* support at least one further operating form such as on-prem ([TED 774537-2026](https://ted.europa.eu/de/notice/774537-2026/pdf)).
- **Outside Germany:** SaaS is the default in the sample (Olten, Norway, Alicante, Poland's state platform).

**Licensing is moving from perpetual to rental, except at the very top.** More than ten 2024–2026 direct awards record installed bases being forced onto subscription. Ansbach was told its purchased licences lose maintenance after 2027 ([TED 366529-2026](https://ted.europa.eu/de/notice/366529-2026/pdf)). Stuttgart, Potsdam, Cottbus, Mülheim, ITK Rheinland and IKT-Ost record similar switches. The metrics seen are named users, user counts with growth schedules, pay-per-use and user-count packages. No per-inhabitant or concurrent-user licensing was found. At the top end the trend reverses: NRW asks for an "unbefristete Kauflizenz" as an unlimited Landeslizenz.

**Quality usually outweighs price, but concepts, demos and references are what get scored.** In about 19 municipal procedures with published weights, the price weight was distributed as follows:

| Price weight | Procedures | Examples |
|---|---|---|
| ≤ 30 % | 10 | Koblenz, Wiesbaden, Frankenthal, Herten, Grömitz, Dillenburg |
| 40–50 % | 7 | Mannheim, Tettnang, BSR, IHK GDi |
| ≥ 60 % | 2 | Landkreis Harz 60 %, a WORM hardware extension 70 % |

The scored quality elements go well beyond the requirement catalogue. They include solution concepts, a **Teststellung** (25 % in Frankenthal), negotiation rounds or presentations (25 % in Mayen-Koblenz), and Wiesbaden's "Erfüllungsgrad der Sollfunktionen" at 40 % ([TED 237400-2024](https://ted.europa.eu/de/notice/237400-2024/pdf); [TED 492298-2024](https://ted.europa.eu/de/notice/492298-2024/pdf); [TED 309517-2024](https://ted.europa.eu/de/notice/309517-2024/pdf)). State tenders weight price more heavily: NRW 60/40, Dataport 50/50, the Hessian agency 30/70. The Bundesagentur scores with the UfAB "Richtwertmethode" and a 4,000-of-7,500-point quality floor. Abroad, Olten weights price at 35 %, Geertruidenberg at 20 % and the Finnish Prime Minister's Office at 60 % ([Olten Pflichtenheft](https://www.olten.ch/_docn/4693924/6.01_23-08-14_do_Gever,_Beilage_1_Pflichtenheft.pdf); [TenderNed TN-475660](https://www.tenderned.nl/papi/tenderned-rs-tns/v2/publicaties/362829/pdf); [TED 87860-2026](https://ted.europa.eu/en/notice/87860-2026/pdf)). Contract terms are long: 48 months plus options at state level, up to ten years in Mannheim, up to twelve in the Netherlands.

## Functional demand centres on integration, migration and the Schriftgut core

*Evidence base for this section:*

- *DE federal/state: aggregator summaries of four system tenders.*
- *DE municipal: explicit mentions in TED notice texts (about 45 procedures), which undercount catalogue-only items.*
- *Europe: five primary or summary documents.*
- *A/B status is mostly inferred, because item-level catalogues were not public. The exception is where a notice or federal guidance states the status.*

The single most frequent municipal demand, with about 16 procedures, is integration of existing **Fachverfahren** via "Schnittstellen". Buyers price it in. Mannheim reserves 100 person-days for "Nachprogrammierungen, insbesondere von Schnittstellen zu … Fachverfahren" and 80 person-days for legacy migration. Stadthagen scores references at 400 points for the number of integrated Fachverfahren, 300 for integration with the dominant commercial office and mail suite, and 400 for integration with open-source office and mail programs ([TED 581200-2025](https://ted.europa.eu/de/notice/581200-2025/pdf); [TED 586028-2026](https://ted.europa.eu/de/notice/586028-2026/pdf)). At state level, **CMIS** appears in three of four tenders, twice as the integration point for an external system. In NRW it connects the state workflow system "E-Laufmappe"; in the BAföG tender it connects the BAföG Fachverfahren with automatic document assignment. NRW additionally lists WebDAV, a .NET REST API, OData, an ERP archive-link interface and RFC for bidirectional ERP↔DMS metadata. Buyers treat the E-Akte as a records backend that other systems plug into.

The Schriftgut core is near-universal and normally a must. Both OK-EVA's Baustein E-Akte and the tenders require:

- Aktenplan-based Akte–Vorgang–Dokument structure
- configurable Aktenzeichen
- revision-safe versioning and logging
- retention periods with a multi-stage deletion/Aussonderung process
- Vier-Augen-Löschung (Dataport)
- full-text, fuzzy and relevance search (Dataport)

OK-EVA states that "die E-Akte muss den Im- und Export gemäß dem jeweils aktuellen Stand des Datenaustauschstandards XDOMEA ermöglichen" ([OKeVA-eAkte, search extract](https://www.digitale-verwaltung.de/SharedDocs/downloads/Webs/DV/DE/PDFs/OKeVA-eAkte.pdf?__blob=publicationFile&v=2)). Municipalities test Aktenplan support against real use. Stadthagen awards 200 points only if "ein kommunaler Aktenplan im DMS" is fully productive at a reference site. Vaterstetten notes that the Bayerischer Einheitsaktenplan "wird derzeit nur teilweise befolgt" ([TED 692350-2026](https://ted.europa.eu/de/notice/692350-2026/pdf)). The Geschäftsgang is less visible in the summaries; NRW delegates it to E-Laufmappe. The Bundesarchiv's 2025 mapping of the E-Akte Bund gives the public federal proxy: Zuschreibung, Mitzeichnung, Billigung/Schlusszeichnung, Zeichnungsleiste, Zeichnungsvorbehalt, Votum, Kenntnisnahme, Wiedervorlage, Versand with PDF rendering and Umlaufmappe ([Bundesarchiv Handreichung Verfügungen EAB](https://www.bundesarchiv.de/assets/bundesarchiv/de/Downloads/Erklaerungen/Handreichung_Verfuegungen_EAB_Sept.2025.pdf)).

Several standards that a product team might expect are rare or absent in the notice and summary texts. **XRechnung is not named literally in any state or municipal notice found.** Instead, the **invoice/Anordnung workflow** is a classic entry use case: Gießen introduced its DMS in 2017 "um das Rechnungs- und Anordnungswesen papierlos zu gestalten", and Oldenburg, Forst, eGo-Saar and the Hessian agency follow the same pattern ([TED 404654-2025](https://ted.europa.eu/de/notice/404654-2025/pdf)). **OZG/FIM/XTA appears only as generic "OZG/Bürgerportal" coupling**, in two municipal procedures (Oberspreewald-Lausitz and Dahme-Spreewald) and none at state level. **Scanning is being split off.** Dataport wants a DMS "explicitly without scanning functions" but with scan import per TR-RESISCAN. Scanning and digitisation are bought as separate service procedures, for example Solingen's digital mailroom hardware and Bad Kreuznach's 30,000 personnel files ([TED 396078-2025](https://ted.europa.eu/de/notice/396078-2025/pdf); [TED 455607-2025](https://ted.europa.eu/de/notice/455607-2025/pdf)). Mobile work appears as a responsive browser client usable on an iPad (NRW) and as "perspektivisch … offline und mobiles Arbeiten" (Koblenz, Frankenthal's "Mobiler/Offline Client", Wiesbaden) ([TED 126072-2024](https://ted.europa.eu/de/notice/126072-2024/pdf)). AI is optional (NRW, IHK GDi).

| Requirement | DE Bund/Länder (n=4 system tenders) | DE municipal & Körperschaften (≈45 notice texts) | EU / CH / NL / FI / ES / NO (n=5) | Typical status (evidence) |
|---|---|---|---|---|
| Fachverfahren / ERP integration | 3/4 (+BA 130 interfaces) | ~16 | 3/5 documented API; NL priced integration options | Must (reference-scored in Stadthagen, HU Berlin minimum reference) |
| Workflow / Vorgangsbearbeitung / Freigabe | 4/4 | ~9 | 4/5 | Must |
| Migration from legacy system | 4/4 | ~7 | 4/5 | Must; migration reference mandatory in T5 |
| Rollen-/Rechtemanagement (function + object rights) | 4/4 | not literal | AD integration in ES | Must |
| Akte–Vorgang–Dokument / Aktenzeichen | 3/4 | 5–6 (Fallakten, Personalakte) | 3/5 classification | Must (OK-EVA) |
| Aktenplan management/conformity | 1–2/4 | 6 | CH Registraturplan | Must; productive municipal Aktenplan scored |
| Revision-safe versioning and logging | 3/4 | not literal | ES signed index and case closure | Must |
| CMIS | 3/4 | not literal | 0/5 | Must where an external workflow or Fachverfahren connects |
| Multi-tenancy (Mandantenfähigkeit) | 3/4 (NRW ≥25 tenants) | shared frameworks (IHK 79, eGo-Saar, KITU) | — | Must for state and shared frameworks |
| Export / portability / Akteneinsicht PDF | 3/4 | — | ES ENI export, CH exit option | Must |
| xdomea (and XJustiz) | 2/4 each | 0 literal | national equivalents 3/5 (eCH, NTI, Noark) | Must per OK-EVA and archive law |
| Retention / Aussonderung / Löschkonzept | 2/4 | 3 (archive hand-over) | 5/5 | Must (statutory) |
| Full-text / metadata search | 2/4 | 2 | — | Must |
| E-mail capture and sending | 2/4 | relief of the mail environment (Koblenz) | — | Must |
| PDF/A (PDF/UA) conversion | 2/4 | — | ES PDF/A + re-sealing | Must |
| SSO (AD/ADFS, SAML 2.0, OAuth) | 2/4 | — | CH SSO compatible with the commercial cloud office suite, ES AD | Must |
| Browser web client / tablet | 2/4 | 4 mobile/offline | CH tablets, ES mobile signing | Must (responsive); native/offline scored |
| openDesk / OSS workplace integration | 2/4 | 1 (400 pts, Stadthagen) | — | Scored / roadmap |
| Office / mail-client integration | 1/4 (+Explorer in NRW) | 2 | 1/5 scored (CH) | Often must; increasingly a variant |
| Signatures / eIDAS | 2/4 (one optional) | 0 literal | 3/5 (ES qualified) | Scored / option |
| Input management / digital mailroom | (BA Postkorb) | 5 | ES registry | Scored |
| Invoice workflow | 1/4 | 4 | 0/5 | Entry use case, scored |
| TR-RESISCAN scan import | 1/4 | 2 | — | Must where originals are destroyed |
| TR-ESOR archive connection | 1/4 | 0 | ES re-sealing | Must where evidential value must be preserved |
| Wiedervorlage / Fristen | 1/4 | — | — | Must (OK-EVA) |
| OZG / Bürgerportal coupling | 0/4 | 2 | 3/5 national portals | Should (state); must-leaning (municipal, per FIT-Connect guidance) |
| XRechnung (literal) | 0/4 | 0 | 0/5 (EN 16931) | Implicit via invoice workflow |
| KI functions | 1/4 optional | 1 | — | Optional |
| VS-NfD | 1/4 (within 3 years) | — | — | Roadmap must (police/interior) |
| Council/meeting management | — | (separate RIS) | 3/5 (CH, NO, ES) | Bundled abroad only |

European tenders converge on the same lifecycle (active → semi-active → archive) and the same functions: file plan, workflow and co-reporting (Olten's "Mitbericht"), e-signature, office-suite integration with SSO, templates, migration and documented APIs. What differs is the national label for the archive and exchange interface: eCH-0039/0147/0160/0175 in Switzerland, NTI/ENI in Spain, Noark 5 in Norway. **ISO 15489 and MoReq were cited in none of the primary documents read**; their principles appear only in paraphrase ([Olten Pflichtenheft](https://www.olten.ch/_docn/4693924/6.01_23-08-14_do_Gever,_Beilage_1_Pflichtenheft.pdf)). Spain is the most prescriptive. Alicante's minimum requirements include SaaS, data centres at least 50 km apart, ENI-compliant export and a documented API whose changes must not break integrations ([Diputación Alicante PPT](https://sede.diputacionalicante.es/wp-content/uploads/2023/02/2.-PLIEGO-DE-PRESCRIPCIONES-TECNICAS-V3-1.pdf)).

## Knock-outs sit mostly on the bidder, not the product

*Evidence base for this section: aggregator summaries of T1–T6, TED notice texts, Olten/Alicante primary documents, and federal guidance (BFIT-Bund, BSI, EVB-IT). The item-level A/B status of functional requirements could not be verified for any German procedure.*

Across the six state/federal procedures, the visible hard exclusion criteria are about **suitability (Eignung)**, not product features.

| Exclusion criterion (state/federal, T1–T6) | Procedures | Notes |
|---|---|---|
| GWB exclusion-ground declarations | 6/6 | |
| Comparable public-sector E-Akte/DMS references | 5/6 | NRW scores them instead |
| Liability insurance minimum | 4/6 | €2 m (Hessian agency, incl. cyber) to €10 m personal injury / €3 m property (NRW) |
| Russia-sanctions declaration | 4/6 | |
| Security clearance of personnel | 3/6 | NRW: ≥5 SÜ2-cleared staff for the full term; Dataport: § 34 HmbSÜGG; BA: Ü2 for all staff |
| German language | 3/6 | BA: B2 as A-criterion |
| ISO 9001 | 1/6 (mandatory) | Dataport |
| BSI IT-Grundschutz as an A-criterion | 1/6 | BA managed-service tender only |

([tendigo NRW](https://tendigo.de/ausschreibung/e-akte-d1f04d8ac1); [tendigo Dataport](https://tendigo.de/ausschreibung/rahmenvertrag-e-akte-9a1fd6f1eb); [tendigo BA](https://tendigo.de/ausschreibung/managed-service-e-akte-2027-46c71665c0); [tendigo Hessen Agentur](https://tendigo.de/ausschreibung/implementierung-betrieb-und-weiterentwicklung-eines-dokument-cf1a866a56)).

The reference requirements are the sharpest knock-outs for a new product. Dataport demands at least one comparable E-Akte rollout in the last three years with six months in production ("without it, the bidder is excluded"). The Hessian agency demands DMS operation for at least two public clients for more than three years plus a migration in the last three years. Municipal eligibility thresholds are lower but similar in shape: Mannheim requires €1 m turnover, €3 m/€1 m insurance, three references in five years and ISO 27001 for the executing branch, or a commitment to certification by go-live ([TED 581200-2025](https://ted.europa.eu/de/notice/581200-2025/pdf)).

Product-side requirements are mostly **scored or roadmap-gated** rather than knock-outs in the visible material. There are three exceptions.

**Accessibility.** BITV 2.0 explicitly covers "elektronische Aktenführung" ([BITV 2.0 § 3](https://www.gesetze-im-internet.de/bitv_2_0/__3.html)). BFIT-Bund's procurement text modules (23 Nov 2026) say EN 301 549 conformance "ist daher in aller Regel als A-Kriterium in der Leistungsbeschreibung zu verankern". They recommend accessibility B-criteria at 20–40 % of the quality score with a minimum threshold. They state that "Selbstauskünfte und Selbstbewertungen (z. B. VPATs) ersetzen keinen Nachweis!" Proof for standard software is due before award, and a bidder is excluded if any criterion cannot be met within 24 months ([BFIT-Bund Textbausteine](https://publikationen.bfit-bund.de/textbausteine-vergabe-kaufsoftware-ohne-customizing/1.0/docs/Textbausteine-Vergabe-Kaufsoftware-ohne-Customizing.pdf)). NRW requires BITV NRW evidenced per release; BAföG requires BITV 2.0 / EN 301 549. Municipal notices treat accessibility only as a soft wish (Koblenz), so the knock-out risk is concentrated at federal and state level.

**Operating and scale constraints written into the Leistungsbeschreibung (NRW).** These include ≥99.9 % availability, geo-redundant data centres at least 100 km apart, BSI-compliant tenant separation for ≥25 tenants and ≥25,000 users per system, offline-capable core functions, and an annual LTS release with ≥24 months support. They come with SLA response/restore times of 1 h/4 h (blocking), 2 h/8 h (hindering) and 4 h/32 h (minor), and a mass re-assignment of 3,000 files, 9,000 cases and 10,000 documents within 4 h ([beschaffungsmarkt-office NRW](https://www.beschaffungsmarkt-office.de/oeffentliche_ausschreibung_vobvol_details_40219_Duesseldorf_E_Akte_3184402.html)). Dataport adds vulnerability-fix deadlines of 48 h for critical, 7 days for high, 30 days for medium and 90 days for low severity.

**Cloud attestation for SaaS.** Vaterstetten requires "ein gültiges BSI-C5-Testat, eine Zertifizierung nach ISO/IEC 27001 oder ein gleichwertiger Nachweis" for the data-centre operation. IHK GDi requires ISO 27001-certified operation in Germany. For federal cloud use, the BSI Mindeststandard for external cloud services (v2.1) applies; C5 is the usual route, though not verified as strictly mandatory ([TED 692350-2026](https://ted.europa.eu/de/notice/692350-2026/pdf); [BSI Mindeststandard](https://www.bsi.bund.de/EN/Themen/Oeffentliche-Verwaltung/Mindeststandards/Externe_Cloud-Dienste/Externe_Cloud-Dienste.html)).

Beyond these three, security appears as baseline duties rather than certificates. A typical state template asks for protection "wenigstens gemäß BSI IT-Grundschutz mit dem Schutzbedarf 'normal'" plus security and data-protection concepts ([Sachsen Anlage 3](https://www.egovernment.sachsen.de/download/Anlage_3_Leistungsbeschreibung.pdf)). ISO 27001 and pentest qualifications are listed "if available" in NRW, and ISO 27001 appears in about five municipal procedures. **No sample tender required Common Criteria, and none made a TR-RESISCAN or TR-ESOR certificate a bidder exclusion criterion.** The TRs enter as conformity of the overall solution, either the scan process or the preservation component.

**Sovereignty.** This appears in four forms: open standards, openDesk integration (NRW, Dataport), container deployability per the Deutsche Verwaltungscloud-Strategie, and exit capability. The tenders found never require the DMS itself to be open source. Open-source priority is statutory only in Schleswig-Holstein and Thüringen, and the federal Vergabebeschleunigungsgesetz (in force 1 July 2026) added no OSS-by-default rule ([Heuking](https://www.heuking.de/de/news-events/newsletter-fachbeitraege/artikel/vergabebeschleunigungsgesetz-gilt-ab-01072026.html)). Contracts follow EVB-IT, which appears in six municipal procedures. The **EVB-IT 2026 revision (in force 1 March 2026) now writes OSS rules, SBOM delivery and Störungsklassen with reaction/recovery times into EVB-IT System and Pflege S** ([IT-Recht-Kanzlei EVB-IT System](https://www.it-recht-kanzlei.de/EVBIT/6/EVB-IT_System.html); [EVB-IT Pflege S](https://www.it-recht-kanzlei.de/EVBIT/4/EVB-IT_Pflege_S.html)). Training and rollout support are in all four state system tenders, and German-language support in most. Abroad, sovereignty takes softer forms: data-location disclosure in Olten, "some services must be produced in Finland" at the Finnish Prime Minister's Office, and ENS ALTA as a mandatory requirement in recent Spanish pliegos.

## The 2026 reference set: what each standard means in a bid

*Evidence base for this section: official specifications and agency pages.*

| Standard / catalogue | Current version (Nov 2026) | How tenders use it |
|---|---|---|
| OK-EVA (successor to DOMEA) | Bausteine 2012–2016, Glossar v2.0; no revision since 2023 found | Functional reference model: Aktenplan, Akte/Vorgang/Dokument, versioning, logging, Wiedervorlage, Vertretung, xdomea, Mandantenfähigkeit definition ([OKeVA Glossar](https://www.digitale-verwaltung.de/SharedDocs/downloads/Webs/DV/DE/PDFs/OKeVA-Glossar.pdf?__blob=publicationFile&v=2)) |
| E-Akte Bund Geschäftsgang | Bundesarchiv Handreichung Sept 2025; Langzeitspeicherung requirements Jan 2026 | Public proxy for federal Geschäftsgang verbs; Ablegen/Recherchieren/Bereitstellen/Rückholen/Erhalten/Aussondern/Löschen as "müssen" ([Bundesarchiv DZAB](https://www.bundesarchiv.de/assets/bundesarchiv/de/Downloads/Unterlagen_abgeben/Digitales_Zwischenarchiv/2026-01-01_Umsetzung_funktionaler_Anforderungen_an_die_Langzeitspeicherung.pdf)) |
| xdomea | **4.0.0 (08.11.2024)**, not compatible with 3.1.0; Kurzbeschreibung V1.7 (18.09.2025) | Binding since IT-PLR 2017/39. Tenders should require only the needed message groups; vendors must state the groups and versions they support. Typical must: Aussonderung 0501–0507 and Abgabe 0401–0403; Zwischenarchivierung 07xx for DZAB users ([xdomea 4.0.0](https://www.xrepository.de/api/xrepository/urn:xoev-de:xdomea:kosit:standard:xdomea_4.0.0:dokument:Spezifikation_zu_xdomea_4.0.0); [Kurzbeschreibung](https://www.xoev.de/sixcms/media.php/13/xdomea%20-%20Kurzbeschreibung%20mit%20Hinweisen%20zur%20Nutzung%20und%20Profilierung%20%28Version%201.7%20vom%2018.09.2025%29.pdf)) |
| Bundesarchiv xdomea intake | Accepts 0503 up to 3.1.0 **and** 4.0.0 (guidance 1 Jan 2026) | Dual-version support needed during transition ([Bundesarchiv Aussonderung](https://www.bundesarchiv.de/assets/bundesarchiv/de/Downloads/Erklaerungen/2026-01-01_Aussonderung_elektronischer_Unterlagen.pdf)) |
| XRechnung / EN 16931 | **3.0.2** (validator config 20 Jun 2024); 4.0 announced but not final per KoSIT | Receive, validate, visualise, file the XML as the legal original ([KoSIT validator config](https://github.com/itplr-kosit/validator-configuration-xrechnung)) |
| OZG transport | OSCI/XTA 2 (EfA RT61) or FIT-Connect (RT62) | DMS or virtual post office must receive online-service applications ([OZG ST Anbindungsleitfaden](https://ozg.sachsen-anhalt.de/fileadmin/Bibliothek/Politik_und_Verwaltung/MF/OZG/Bilder/Themenfeld_Bildung/Dokumente_zur_Mitnutzung/OZG_ST_Anbindungsleitfaden_V1.7.pdf); [IT-PLR 2022/32](https://www.it-planungsrat.de/fileadmin/beschluesse/2022/Beschluss2022-32_FIT-Connect_AL4_Folien.pdf)) |
| TR-RESISCAN (BSI TR-03138) | **v1.5 (Dec 2024)**, Annex P valid from 11.12.2024 | Scan process conformity; certificate optional, usable as an award criterion ([BSI TR-RESISCAN](https://www.bsi.bund.de/EN/Themen/Oeffentliche-Verwaltung/Moderner-Staat/Ersetzendes-ScannenTR-Resiscan/ersetzendes-scannentr-resiscan_node.html)) |
| TR-ESOR (BSI TR-03125) | **v1.3 (12.01.2024)** | State of the art for eIDAS preservation; middleware interface, evidence records (RFC 4998/6283) ([BSI TR-03125](https://www.bsi.bund.de/EN/Themen/Unternehmen-und-Organisationen/Standards-und-Zertifizierung/Technische-Richtlinien/TR-nach-Thema-sortiert/tr03125/BSITR03125.html)) |
| BSI C5 | **C5:2026** succeeds C5:2020 | SaaS hosting attestation, alternative to ISO 27001 ([BSI C5](https://www.bsi.bund.de/EN/Themen/Unternehmen-und-Organisationen/Informationen-und-Empfehlungen/Empfehlungen-nach-Angriffszielen/Cloud-Computing/Kriterienkatalog-C5/C5_AktuelleVersion/C5_AktuelleVersion.html)) |
| BSI Mindeststandard external cloud | v2.1 (15.12.2022) | Binding for federal cloud use |
| BITV 2.0 / EN 301 549 | EN 301 549 **v3.2.1** (WCAG 2.1 A/AA); v4 with WCAG 2.2 expected; BFIT-Bund text modules 23.11.2026 | A-criterion with independent test report; B-criteria 20–40 % of quality ([BFIT-Bund](https://publikationen.bfit-bund.de/textbausteine-vergabe-kaufsoftware-ohne-customizing/1.0/docs/Textbausteine-Vergabe-Kaufsoftware-ohne-Customizing.pdf)) |
| EVB-IT | 2026 revision in force **01.03.2026**; EVB-IT Cloud (2022) only formally adjusted | OSS, SBOM, Störungsklassen, reaction/recovery times ([IT-Recht-Kanzlei](https://www.it-recht-kanzlei.de/evb-it-umfassend-%C3%BCberarbeitet.html)) |
| UfAB | 2018 (no successor found) | A/B criteria, Richtwertmethoden ([cosinex](https://blog.cosinex.de/2018/05/09/ufab-2018-veroeffentlicht-weniger-bewertungsmethoden/)) |
| Löschkonzept | DIN 66398 **withdrawn**, replaced by DIN EN ISO/IEC 27555:2025-09 | Löschklassen with start event and period ([DIN Media](https://www.dinmedia.de/de/norm/din-66398/249218525)) |
| GoBD / retention | Buchungsbelege **8 years** since 1.1.2025 (BEG IV) | Retention defaults for finance records ([IHK Karlsruhe](https://www.ihk.de/karlsruhe/fachthemen/steuerrecht/aktuelles/neuer-inhalt4-buerokratieentlastungsgesetz-6347138)) |
| Deutsche Verwaltungscloud | Rahmenwerk Zielarchitektur v2.5.5 (09.10.2023) | Container/Kubernetes portability ([DVS Rahmenwerk](https://it-planungsrat.de/fileadmin/it-planungsrat/foederale-zusammenarbeit/Gremien/AG_Cloud/20231009_DVS-Rahmenwerk_Zielarchitektur_v2.5.5.pdf)) |
| Swiss GEVER | eCH-0160 **v1.3.0** (18.07.2024); eCH-0147 V1.2; eCH-0039 V1.00 | Archive submission and dossier exchange ([eCH-0160](https://www.ech.ch/sites/default/files/imce/eCH-Dossier/eCH-Dossier_PDF_Publikationen/Hauptdokument/STAN_d_DEF_2024-07-18_eCH-0160_V1.3.0_ArchivischeAblieferungsschnittstelle.pdf)) |
| International RM | ISO 15489-1:2016, ISO 16175-1:2020, MoReq2010 | Cross-check only; not cited in 2023–2026 tenders read |

Two version facts matter directly for OG Doc. First, xdomea 4.0.0 and 3.1.0 are mutually incompatible while the Bundesarchiv still accepts both, so a 4.0-only implementation is a risk with archives that have not switched. Second, the xdomea specification asks vendors to declare supported message groups per version. A conformity statement is therefore a cheap, expected bid artefact.

## OG Doc covers the core but misses where buyers concentrate

*Evidence base for this section: the OG Doc inventory (repository state P103-S4, v1.0.1), mapped against the frequencies above. Severity weighs German frequency and centrality:*

- *blocker: fails a must or knock-out in the central state or municipal tenders*
- *important: scored, frequent, or a must in a significant segment*
- *nice-to-have: rare, optional, or foreign-market only*

*Status links point to repository documents.*

OG Doc's strengths line up with the OK-EVA core and with several items that competitors must still prove. **Built** capabilities include:

- file plan hierarchy ([ADR 0059](../../adr/0059-egov-paket-aktenplan-hierarchie-und-mehrstufige-vs-einstufung.md))
- reference numbers, drafts, retention, legal hold, records quarantine and four-eyes forced deletion
- circulation routes that can be changed mid-run ([ADR 0249](../../adr/0249-changing-running-processes-and-lane-semantics.md))
- delegation and Wiedervorlagen
- per-document VS classification up to STRENG GEHEIM ([ADR 0114](../../adr/0114-per-document-classification-level.md))
- full-text and fuzzy search (ADR 0012)
- validation of incoming PAdES/CAdES signatures against EU trusted lists ([ADR 0248](../../adr/0248-validating-externally-signed-incoming-documents.md))
- xdomea Abgabe 0401 export and import ([ADR 0126](../../adr/0126-xdomea-general-exchange-split-download-upload-not-federation-hub.md))

**Built and live-verified** are XRechnung/ZUGFeRD recognition against all 66 KoSIT test cases ([ADR 0280](../../adr/0280-e-invoices.md)), batch scanning with separator sheets ([ADR 0281](../../adr/0281-batch-scanning.md)), and a CVE-closing release process ([ADR 0282](../../adr/0282-versioning-and-closing-cves.md)). CycloneDX SBOMs ship in every image ([ADR 0271](../../adr/0271-software-components-inventory.md)), which is exactly what EVB-IT 2026 now demands.

The gaps cluster in integration, migration, tenancy, identity and evidence:

| Requirement | DE frequency / centrality | OG Doc status (inventory) | Gap severity |
|---|---|---|---|
| Migration from third-party DMS and file shares (with history and rights) | 4/4 state, ~7 municipal, 4/5 EU; migration reference mandatory (Hessian agency); Mannheim 80 PT | **Unclear/absent**: migration-service pairs only OG Doc installations (built, environment-blocked); xdomea import and CMIS are the only generic paths ([migration-service](../../services/migration-service.md); [ADR 0034](../../adr/0034-migration-service-direct-pairing-and-generic-connector-service-tasks.md)) | **Blocker** |
| Multi-tenancy with strict separation, cross-tenant rights, central admin | 3/4 state (NRW ≥25 tenants; BAföG cross-Land); shared municipal frameworks | **Declined by design** (one installation per customer + fleet management, Konzept §3a) | **Blocker** for state/framework tenders; none for single municipalities |
| Fachverfahren integration via open interfaces | ~16 municipal (most frequent), 3/4 state | REST API via gateway and Connector SDK **built** ([extension points](../../extension-points.md)); no packaged Fachverfahren connectors | **Important** (delivery capability rather than missing feature) |
| CMIS as integration point for workflow/Fachverfahren | 3/4 state | CMIS 1.1 Browser Binding **built** as a subset, "not a complete CMIS 1.1 server"; full scope **declined/deferred**; real clients environment-blocked ([ADR 0036](../../adr/0036-cmis-connector-from-scratch-browser-binding.md); [cmis-connector](../../services/cmis-connector.md)) | **Blocker** where CMIS is the named integration point (NRW, BAföG) |
| ERP archive interface (archive-link, RFC, OData) | NRW, Hessian agency, HU Berlin minimum reference | **Declined/open**, to be re-weighed after this research ([IMPLEMENTATION_PLAN](../../../IMPLEMENTATION_PLAN.md)); OData absent; common in mature commercial DMS | **Important** (blocker in ERP-centred tenders) |
| SSO with AD/ADFS via SAML 2.0; directory sync | 2/4 state (NRW literal SAML 2.0/OAuth) | OIDC SSO **built**; Kerberos built but not live with a real ticket ([ADR 0062](../../adr/0062-sso-automatischer-login-oidc-redirect-und-optionales-kerberos.md)); SAML **declined/deferred**; AD group mapping built, but no user/group sync ([ADR 0153](../../adr/0153-ad-group-mapping-composite-rules-default-role-four-eyes-export.md); [auth-service](../../services/auth-service.md)) | **Blocker** (cheap to close) |
| Accessibility BITV 2.0 / EN 301 549 with independent test report | 2/4 state; federal guidance: A-criterion, B-weight 20–40 % | Accessibility passes **built** ([ADR 0119](../../adr/0119-accessibility-pass-badges-gender-neutral-text-tagged-pdf-warning.md)); formal conformance claim, WCAG target, accessibility statement **absent**; veraPDF validation **declined** | **Blocker** (federal/state); product + organisational |
| xdomea Aussonderung dialogue 0501/0502/0504–0507, Abgabe confirmations 0402/0403, 3.1.0 compatibility | 2/4 state literal; OK-EVA must; archive law; Bundesarchiv accepts 3.x and 4.0 | 0503 only, xdomea 4.0.0 only (**built**); 0501/0502/0504–0507 not implemented; 3.x compatibility not confirmed ([ADR 0029](../../adr/0029-aussonderung-xdomea-eigenimplementierung-kdbx-plugin.md); [archival-service](../../services/archival-service.md)) | **Blocker** for state/federal and archive-law-bound bodies |
| Federal Geschäftsgang verbs (Mitzeichnung, Schlusszeichnung, Zeichnungsleiste, Zeichnungsvorbehalt, Votum) and Zeichnungsbefugnis | Catalogue must (OK-EVA, E-Akte Bund); Gießen workflow "Anordnung- und Zeichnungsbefugnis" | Co-signers in circulation routes **built** (ADR 0249); signing-authority concept **unclear/absent** | **Important** |
| Aktenplan import (municipal/Einheitsaktenplan; xdomea Aktenplan 0301); Bewertungsvermerk per unit | 6 municipal; productive municipal Aktenplan scored (Stadthagen) | Only config-package JSON import (**built**, [ADR 0058](../../adr/0058-konfigurationspakete-manifest-realm-roles-and-gateway-import-route-split.md)); standard Aktenplan import **unclear** | **Important** |
| HA at scale: 99.9 %, geo-redundancy, Kubernetes, HA database, RTO/RPO | NRW must; container roadmap per DVS | Helm chart **built, environment-blocked** (lint/template only, [ADR 0099](../../adr/0099-helm-single-chart-values-driven-service-map.md)); replicas built ([ADR 0273](../../adr/0273-workflow-service-replicas.md)); no HA database or RTO/RPO documented | **Important** (blocker for NRW-scale) |
| Release lifecycle: LTS with ≥24 months, safe upgrades | NRW must | SemVer releases **built & live-verified**; schema migrations **scoped only** ([ADR 0260](../../adr/0260-database-schema-migrations-scoping.md)); no LTS policy | **Important** |
| BSI-baseline security: TLS between services, encryption at rest | IT-Grundschutz baseline duty; BSI-compliant tenant separation | Internal traffic plain HTTP (**absent in practice**, [ADR 0085](../../adr/0085-federation-hub-certificate-layer-not-transport-mtls.md)); at-rest encryption partial ([ADR 0244](../../adr/0244-mail-connector-mailboxes-in-a-table-with-encrypted-credentials.md)) | **Important** |
| Office and mail-client integration (filing from mail client; Excel) | 1/4 state + Explorer; Stadthagen 300 pts; CH scored | Word add-in only (**built, environment-blocked**, [ADR 0045](../../adr/0045-office-addin-word-only-reused-endpoints-settings-linking.md)); WebDAV direct editing **built** ([ADR 0061](../../adr/0061-office-direktbearbeitung-webdav-edit-token-in-start-url.md)); mail-client add-in **absent** (common in mature commercial DMS) | **Important** |
| openDesk / open-source office integration | 2/4 state; Stadthagen 400 pts | Open-source office suite word-processor extension **built, environment-blocked** (ADR 0046); openDesk not covered by inventory; browser co-editing **absent** | **Important** (rising) |
| Qualified signatures / seals via QTSP | 2/4 state (eIDAS; optional); 3/5 EU | QES **absent/deferred**; HSM, OCSP, XAdES/CAdES creation deferred; internal CA PAdES-B-LTA **built** ([signature-service](../../services/signature-service.md); [ADR 0025](../../adr/0025-signature-service-internal-ca-and-connector-plugin.md)) | **Important** |
| OZG intake via FIT-Connect / XTA 2 | 0/4 state, 2 municipal (generic); catalogue must for municipal back offices | XTA and FIM/OZG **absent**; OSCI **declined** (common in mature commercial DMS) | **Important** (municipal), nice-to-have (state) |
| TR-ESOR preservation | 1/4 state (Dataport) | **Scoped and planned** (Phase 104, [ADR 0279](../../adr/0279-tr-esor-preservation-scoping.md)) | **Important** (already scheduled) |
| TR-RESISCAN-conformant scan import (scan protocol, Transfervermerk) | 1/4 state, 2 municipal | Batch scanning **built & live-verified** on generated scans; no RESISCAN mapping; hot folder/capture integration **absent** | **Important** (small) |
| Invoice/Anordnung workflow with ERP handover | 4 municipal, Hessian agency | E-invoice intake **built & live-verified**; BPMN engine built; no invoice process template; KoSIT legal validation not checked | **Nice-to-have → important** (cheap entry use case) |
| Bulk re-organisation performance | NRW (3,000/9,000/10,000 in 4 h) | k6 load tests **built**; scenario not measured | **Important** (evidence only) |
| Mobile/offline client | 4 municipal (perspective); NRW tablet | Responsive web to 390 px live-checked; native client **absent / not chosen** | **Nice-to-have** |
| End-user AI (classification, extraction) | Optional (NRW, IHK GDi) | **Absent / not chosen** | Nice-to-have |
| VS-NfD capability | NRW within 3 years | Classification and declassification **built**; operational approval not addressed | Nice-to-have (product), organisational |
| Swiss eCH-0039/0147/0160, FR/IT UI; council management | CH/NO/ES only | **Absent** (DE/EN only) | Nice-to-have (secondary markets) |
| Open-source licence of OG Doc itself | Scored sovereignty; SH/TH priority; EVB-IT 2026 OSS clauses | **Unclear/absent** (no LICENSE; "Open source: Yes (planned)") | **Important** (decision, not engineering) |
| Search, retention/legal hold, four-eyes deletion, PDF/A, Akte PDF export, monitoring, SBOM, CVE closing | 2–4/4 state | **Built** / **built & live-verified** | Met |

Two caveats temper this table. First, "built" here means stated as built in an ADR or service document. Environment-blocked items (Kubernetes, real office hosts, real mail tenants, CMIS GUI clients, a second installation) have no production evidence. In a bid they must be described as "provided, not production-proven". Second, the inventory flagged a conflict over the DMS-to-DMS xdomea handoff: [ADR 0159](../../adr/0159-dms-to-dms-xdomea-handoff-implementation.md) records it as built in P43-S1 (live-verified by self-loopback), while the plan still listed it among deferrals. The plan entry was a mistake and was corrected in P103-S5.

## Build order: references first, tenancy decided early

The ordering below weighs German frequency and centrality against effort. It favours items that make OG Doc deployable and citable at a first public customer, because references are the dominant knock-out. Sizes are rough: S ≈ one session, M ≈ one phase, L ≈ several phases.

### Product work

1. **Third-party migration toolkit.** Generic importers for file shares, CSV/manifest metadata, bulk xdomea 3.x/4.0 packages and CMIS pull from a legacy DMS, mapping history and rights, with test-migration and reconciliation reports per tenant or authority. *Evidence:* 4/4 state, about 7 municipal, 4/5 EU; mandatory migration reference (Hessian agency); IHK test migration per chamber as partial acceptance. **L**
2. **Identity completion.** SAML 2.0 federation to AD/ADFS via the bundled identity provider's brokering, an LDAP/AD user and group sync, and a live Kerberos check. *Evidence:* NRW literal "AD/ADFS SSO with SAML 2.0 and OAuth"; Hessian agency directory/SSO; Olten SSO proof. **S–M**
3. **xdomea completion and conformity statement.** Aussonderung 0501/0502/0504–0507 with deletion blocked until archive confirmation, Abgabe 0402/0403, a 3.1.0 read/write profile alongside 4.0.0, and a published per-message-group conformity matrix. *Evidence:* OK-EVA must, archive law, NRW/Dataport, Bundesarchiv dual-version acceptance, xdomea §1.4. **M**
4. **Accessibility to EN 301 549 v3.2.1 / WCAG 2.1 AA.** A gap audit and fixes across user-ui and admin-ui (including clause 11.5 for web), a keyboard concept, accessible HTML/PDF manuals, a draft accessibility statement, and an assistive-technology test environment ready for buyer testing. Plan for WCAG 2.2. *Evidence:* BFIT-Bund A-criterion and 20–40 % B-weight; NRW per-release proof; BAföG BITV 2.0. **M**
5. **Multi-tenancy decision and build.** First an ADR re-opening Konzept §3a against NRW (≥25 tenants, BSI-compliant separation), BAföG (cross-Land rights, delegated central admin) and shared municipal frameworks. Then tenant-scoped data, RBAC and configuration within one installation, or a documented hybrid of fleet installations with cross-tenant identity. *Evidence:* 3/4 state; IHK GDi, eGo-Saar, KITU, IKT-Ost. **L**
6. **Integration surface for Fachverfahren.** Complete the CMIS 1.1 parts that Fachverfahren actually use (navigation, query, versioning, ACLs, change log), publish an OpenAPI/REST contract with a stability policy, add an OData read endpoint, and ship two or three reference connector templates. *Evidence:* ~16 municipal mentions; CMIS 3/4 state; Mannheim's 100-PT interface reserve; Alicante's "API changes must not break integrations". **M**
7. **Operations hardening for state scale.** Implement the scoped schema-migration tooling, TLS/mTLS between services, at-rest encryption for document storage, an HA database topology with documented RTO/RPO, and a first run on a real Kubernetes cluster. Measure NRW's mass re-assignment scenario. *Evidence:* NRW 99.9 %, geo-redundancy, LTS, mass performance; IT-Grundschutz baseline. **M–L**
8. **Geschäftsgang verbs per E-Akte Bund.** Mitzeichnung (parallel and sequential), Schlusszeichnung/Billigung, Zeichnungsleiste, Zeichnungsvorbehalt, Votum and Kenntnisnahme as first-class circulation steps, plus a Zeichnungsbefugnis matrix (i.A./i.V.). *Evidence:* OK-EVA, Bundesarchiv EAB mapping, Gießen signing-authority workflow. **M**
9. **Aktenplan import and Bewertungsvermerke.** Import standard municipal and Einheitsaktenplan files (CSV/XML) and xdomea Aktenplan 0301/0302, and store A/V/B Bewertungsvermerke and retention per Aktenplan unit. *Evidence:* 6 municipal; Stadthagen 200 pts; OK-EVA retention per Betreffseinheit. **S**
10. **Mail-client and open-source office integration.** A mail-client add-in for filing, extending the open-source word-processor extension to spreadsheets, and an openDesk integration (OIDC and a file/office connector). *Evidence:* Stadthagen 300 + 400 pts; NRW/Dataport openDesk; Koblenz's goal of relieving the mail environment. **M**
11. **Qualified signatures and seals via a QTSP connector** (remote signing), plugging into the existing connector principle, with seal support for outbound documents. *Evidence:* Dataport eIDAS, Hessian agency option, CH/NL/ES; eGov package already demands QES for GEHEIM types. **M**
12. **TR-ESOR connection** (Phase 104, already planned). *Evidence:* Dataport; BSI state of the art. **M**
13. **OZG intake.** A FIT-Connect subscriber and an XTA 2 client that create a Vorgang from FIM/XÖV application data, with status feedback. *Evidence:* FIT-Connect/XTA guidance; Oberspreewald-Lausitz and Dahme-Spreewald. **M**
14. **TR-RESISCAN support and capture intake.** Scan-protocol/Transfervermerk metadata, a quality-check step, a process-documentation template, and a hot-folder importer. *Evidence:* Dataport, MHH, Landkreis Wittenberg. **S**
15. **Invoice/Anordnung workflow template** with sachlich/rechnerisch review, approval limits, KoSIT validator integration and an ERP handover hook. Later, the **ERP archive-link connector** (**M**) once a concrete tender requires it. *Evidence:* Gießen, Oldenburg, Forst, eGo-Saar, Hessian agency, NRW. **S**
16. **Deferred nice-to-haves:** offline/mobile client, AI-assisted classification and extraction (with AI Act clauses), eCH-0160/0039 adapters and FR/IT UI for Switzerland. *Evidence:* rare or optional in Germany. **M–L each**

### Organisational and bidder-side work (software cannot solve these)

**Licence and reference strategy.** The most urgent non-software decision is the **open-source licence**, together with publication (for example on OpenCoDE). EVB-IT 2026 OSS clauses, scored sovereignty criteria and the Schleswig-Holstein/Thüringen priority all reward a declared licence, and the inventory shows none. Second is a **reference strategy**. Dataport and the Hessian agency make productive public-sector references mandatory, and Stadthagen scores a productive municipal Aktenplan. A pilot with a municipality or Zweckverband, ideally via a kommunaler IT-Dienstleister, is therefore worth more than any single feature.

**Certificates and attestations.** An **independent BITV/EN 301 549 test report** is required, because a self-declaration is explicitly insufficient. Vendor **ISO 9001** is mandatory at Dataport, and **ISO 27001** is required for Mannheim-type eligibility. A **C5- or ISO 27001-attested German hosting partner** is needed for any SaaS offer.

**Company capacity.** Liability insurance of €2–10 m. **SÜ2-cleared staff** (at least five for NRW) and German-language support. A support organisation able to sign 1 h/4 h restore SLAs and 48 h critical-vulnerability fixes. Accessible training material and e-learning capacity. A written LTS policy. Templates for EVB-IT contracts and data-processing agreements (AVV). For state frameworks that exclude SMEs outright, partnership with an established integrator or state IT provider is the realistic route.

## What remains uncertain

The central uncertainty is the **A/B status of individual functional items**. No German Anforderungskatalog or Bewertungsmatrix could be read: not NRW or BAföG Anlage 7, not Dataport's Kriterienkatalog, not the catalogues of Mannheim, Koblenz or Frankenthal. The "typical status" column is therefore inferred from catalogues, guidance and the few literal "muss" statements. Registering on DTVP, evergabe-online and vergabe.nrw to obtain one or two full catalogues would be the highest-value next step.

**Notice-level counts undercount several items.** Mitzeichnung, OCR, e-mail archiving, xdomea, XRechnung and FIT-Connect probably sit in catalogues rather than notices; their absence from notices proves nothing.

**Further open questions:**

- **Basisdienst follow-up:** whether the 2016 federal Basisdienst contract will be re-tendered.
- **Unread markets:** Bavarian, Lower Saxon and Saxon state tenders, and Austrian Land ELAK tenders, were not found or not readable.
- **xdomea adoption:** which Landesarchive already accept xdomea 4.0.0.
- **XJustiz version:** the current XJustiz version (OG Doc references 3.6.2 in [ADR 0129](../../adr/0129-xjustiz-uebermittlungschriftgutobjekte-general-message.md)) was not researched.
- **Federal cloud rules:** whether the BSI cloud Mindeststandard strictly requires C5.
- **VS-NfD:** how VS-NfD approval of DMS products works in practice.
- **Contract terms:** escrow, exit clauses and data-location wording in E-Akte contracts.
- **Licensing:** whether per-inhabitant licensing persists in municipal frameworks.
- **OG Doc evidence:** live verification of the environment-blocked items is needed before any tender answer claims them.

## Conclusion

The German market rewards something different from what a feature-led roadmap would build. Buyers already assume the records core, and OG Doc largely has it. What they test is whether a product can replace an incumbent without data loss, slot behind their Fachverfahren, ERP and openDesk workplace, serve many authorities from one platform, and prove accessibility and operability to a third party. Lock-in, thin competition and the ongoing forced move to rental licences create real openings for a credible alternative, especially in municipalities, where quality typically outweighs price and live demos are scored. Those openings go to bidders with references, insurance and cleared staff.

For OG Doc the implication is a two-track plan. On the product track, migration, identity, xdomea completion and accessibility make a first public deployment possible and citable, and an early multi-tenancy decision keeps the state frameworks within reach. On the organisational track, a declared open-source licence, an independent BITV test and a partner or pilot customer unlock eligibility in a way no further feature can. Built in that order, OG Doc's existing strengths become bid evidence instead of claims: SBOMs that match EVB-IT 2026, live-verified e-invoice intake and a deep retention model.
