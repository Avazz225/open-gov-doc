# Non-functional requirements, contract frameworks and award criteria in German/European public procurement of e-file (E-Akte) / DMS software, 2023–2026

Scope note: research conducted 2026-11-30. Vendor and product names have been deliberately omitted (also where sources name them). The most detailed primary evidence found is one live state-level E-Akte tender (North Rhine-Westphalia, published 26 Sep 2026), referred to below as the "NRW 2026 E-Akte tender". Many full tender documents (Leistungsbeschreibungen) sit behind e-procurement portal registration and could not be read; where so, this is flagged in Gaps.

## 1. Security & compliance (IT-Grundschutz, C5, ISO 27001, TR-ESOR, TR-RESISCAN, DSGVO, VS-NfD, pentests)

### Takeaway
Security requirements usually appear as baseline duties ("mindestens IT-Grundschutz, Schutzbedarf normal", security and data-protection concept, AVV) rather than as hard certificate exclusion criteria. ISO 27001 and pentest evidence tend to be asked for "if held" or scored, not required as an exclusion criterion. The real exclusion levers are personnel security clearances (SÜ), VS-NfD capability for police/interior use, and, for federal cloud use, the BSI Mindeststandard for external cloud services, for which a C5 attestation is the usual route to compliance. TR-RESISCAN and TR-ESOR come in as functional/process conformity requirements around scanning and long-term preservation. Bidders rarely have to hold certificates for them.

### Cited Findings
- **NRW 2026 E-Akte tender (state administration, ~90,000 users / ~250 authorities)**: lists certifications "if held": ISO 27001, a penetration-testing qualification (TÜV, ISTQB or equivalent), and DIN EN ISO 9001:2015. No BSI certification is mentioned. Hard personnel requirement: **at least 5 staff with valid "SÜ2" security clearance for the entire contract term**. "VS-NfD" further development is required within 3 years of award, as is cloud capability within 3 years. Core functions must not depend on an internet connection. — [tendigo summary of NRW E-Akte tender](https://tendigo.de/ausschreibung/e-akte-d1f04d8ac1)
- The same tender requires "BSI-konforme Mandantentrennung" (BSI-compliant tenant separation) and clusterability. — [beschaffungsmarkt-office listing, Los-ID 3184402](https://www.beschaffungsmarkt-office.de/oeffentliche_ausschreibung_vobvol_details_40219_Duesseldorf_E_Akte_3184402.html)
- A typical Saxon e-government platform specification (not an E-Akte, but the same state template style) requires data security "wenigstens gemäß BSI IT-Grundschutz mit dem Schutzbedarf 'normal'", plus an IT security concept according to IT-Grundschutz and a data-protection concept. — [Sachsen Anlage 3 Leistungsbeschreibung](https://www.egovernment.sachsen.de/download/Anlage_3_Leistungsbeschreibung.pdf)
- A market scan of ~1,925 German tenders over 120 days found "BSI-Grundschutz", "Rahmenvertrag", "DSGVO", "EVB-IT" and "Barrierefrei BITV" to be the most frequent recurring requirement terms in IT tenders. — [ausschreibungen.io report](https://ausschreibungen.io/ressource/report-ausschreibungen-organisieren)
- The **BSI Mindeststandard "Nutzung externer Cloud-Dienste"** (issued under § 8 Abs. 1 BSIG, binding for the federal administration; current version 2.1 dated 15.12.2022) governs federal use of external cloud services. — [BSI Mindeststandard page](https://www.bsi.bund.de/EN/Themen/Oeffentliche-Verwaltung/Mindeststandards/Externe_Cloud-Dienste/Externe_Cloud-Dienste.html); [WEKA summary](https://www.weka.de/datenschutz/mindeststandard-fuer-externe-cloud-dienste/)
- A C5 Type 2 attestation is described as the simple way to demonstrate basic conformity with that Mindeststandard. This is a cloud-provider source with an interest in the point, and whether the Mindeststandard strictly mandates C5 was not verified in the original text. — [AWS Germany blog](https://aws.amazon.com/de/blogs/germany/warum-ein-c5-testat-kein-freifahrtschein-ist-und-worauf-sie-achten-sollten)
- **C5:2026** has been published as the successor to C5:2020. — [KPMG](https://kpmg.com/de/de/themen/digital-transformation/cloud-transformation/mindestanforderungen-fuer-die-sicherheit-von-cloud-diensten.html); [BSI C5 current version page](https://www.bsi.bund.de/EN/Themen/Unternehmen-und-Organisationen/Informationen-und-Empfehlungen/Empfehlungen-nach-Angriffszielen/Cloud-Computing/Kriterienkatalog-C5/C5_AktuelleVersion/C5_AktuelleVersion.html)
- **TR-RESISCAN (BSI TR-03138)** specifies how a scanning process must be designed so that paper originals can be replaced by scans ("ersetzendes Scannen"). **TR-ESOR (BSI TR-03125)** covers preserving the evidential value of cryptographically signed documents ("beweiswerterhaltende Aufbewahrung"). The TR-ESOR middleware is expected to manage separate tenants. — [BSI TR-ESOR Leitlinie](https://www.bsi.bund.de/SharedDocs/Downloads/DE/BSI/Publikationen/TechnischeRichtlinien/TR03125/BSI_TR-ESOR-LEIT.pdf?__blob=publicationFile&v=5); [BSI TR-ESOR main document](https://www.bsi.bund.de/SharedDocs/Downloads/DE/BSI/Publikationen/TechnischeRichtlinien/TR03125/BSI_TR_03125_V1_2_1.pdf?__blob=publicationFile&v=2); [BSI presentation on TR-RESISCAN](https://www.bj.admin.ch/dam/de/sd-web/aI831mWhH5BM/astrid-schumacher-d.pdf)
- The federal "Organisationskonzept elektronische Verwaltungsarbeit" (OKeVA) defines "Mandantenfähigkeit" as the ability to provide data-protection-wise, organisationally and technically closed units (e.g. per authority). Tenders reuse this definition. — [OKeVA Glossar v2.0](https://www.digitale-verwaltung.de/SharedDocs/downloads/Webs/DV/DE/PDFs/OKeVA-Glossar.pdf?__blob=publicationFile&v=2)
- The **EVB-IT 2026 revision** (in force 01.03.2026) adds Open Source Software rules, **SBOM ("Software Bill of Materials")**, data protection, confidentiality and IT security clauses into EVB-IT System and EVB-IT Pflege S. — [IT-Recht-Kanzlei, EVB-IT Pflege S](https://www.it-recht-kanzlei.de/EVBIT/4/EVB-IT_Pflege_S.html); [IT-Recht-Kanzlei, EVB-IT System](https://www.it-recht-kanzlei.de/EVBIT/6/EVB-IT_System.html)
- Standard exclusion declarations in 2026 tenders: tax and social-security compliance, Mindestlohngesetz, Wettbewerbsregister, Lieferkettensorgfaltspflichtengesetz (LkSG), and the **EU Russia sanctions clause (Art. 5k Reg. 833/2014)**, which also covers subcontractors above 10% of contract value. — [tendigo NRW tender](https://tendigo.de/ausschreibung/e-akte-d1f04d8ac1)

### Inferences
- For DMS vendors the main gatekeepers are (a) security-cleared staff (SÜ2) for interior/police/justice customers, (b) VS-NfD readiness (often allowed as a roadmap item, as in NRW), and (c) for SaaS, C5 attestation of the hosting platform. ISO 27001 at the vendor tends to earn points, not decide eligibility.
- SBOM delivery and OSS licence transparency moved from "nice to have" to a standard contractual duty with the EVB-IT 2026 revision. Vendors should expect to supply SBOMs with every program version.
- TR-RESISCAN and TR-ESOR conformity is typically required of the overall solution (scan process, preservation component or interface to a TR-ESOR middleware). Vendors are rarely asked to hold a BSI TR certificate themselves. This is inferred from how the TRs are structured; no tender text was found that makes a TR certificate an exclusion criterion.

### Gaps
- No full E-Akte Leistungsbeschreibung was found that names specific IT-Grundschutz Bausteine (e.g. APP.3.x, OPS.2.2 Cloud-Nutzung, CON.1/CON.3). The relevance of APP/OPS/CON Bausteine is therefore not evidenced by a tender quote.
- No tender was found that requires Common Criteria certification of a DMS. It appears not to be demanded, but this is unverified.
- Whether the BSI Mindeststandard 2.1 strictly mandates a C5 attestation (or only accepts it as one route) was not verified in the original PDF.
- No evidence was found on how often "ISO 27001 auf der Basis von IT-Grundschutz" (as opposed to native ISO 27001) is specifically requested.
- No quantitative data was found on how often pentests are required (as opposed to merely listed).

## 2. Accessibility (BITV 2.0, EN 301 549, WCAG, accessibility statement)

### Takeaway
For the public sector, accessibility is legally mandatory, and federal guidance recommends making EN 301 549 conformance an **A-criterion (exclusion)**. The required proof is an independent test report ("Prüfbericht einer unabhängigen Prüfstelle"); vendor self-declarations such as VPATs are expressly not sufficient. The BITV 2.0 explicitly covers electronic file management ("elektronische Aktenführung"), so it applies to E-Akte software directly.

### Cited Findings
- BITV 2.0 supplements the federal BGG and sets DIN EN 301 549 as the reference standard. It also applies to "elektronisch unterstützte Verwaltungsabläufe und elektronische Aktenführung". — [Uni Bielefeld, Rechtsgrundlagen barrierefreie Beschaffung](https://www.uni-bielefeld.de/einrichtungen/zab/projekte/barrierefreie-verwaltung/Rechtsgrundlagen_Barrierefreie_Beschaffung.pdf); [BITV 2.0 § 3](https://www.gesetze-im-internet.de/bitv_2_0/__3.html)
- A federal tender text: "IT-Lösungen der Bundesverwaltung müssen gemäß § 4 BGG … nutzbar sein … gemäß § 3 Abs. 1 BITV 2.0 … wahrnehmbar, bedienbar, verständlich und robust". An external BITV test is named as a reliable proof ("belastbarer Nachweis"). — [BAköV Leistungsbeschreibung](https://www.bakoev.bund.de/SharedDocs/Downloads/LG_1/RV_E_Learning_Leistungsbeschreibung.pdf?__blob=publicationFile&v=2)
- **BFIT-Bund procurement text modules ("Textbausteine Vergabe – Kauf von Standard-Software ohne Customizing", version dated 23.11.2026)**, from the committee under § 5 BITV 2.0, working group AG 2 Software. Points relevant to vendors:
  - Compliance with EN 301 549 "ist daher in aller Regel als A-Kriterium in der Leistungsbeschreibung zu verankern". Tenders should reference the currently valid version (§ 3 Abs. 2 BITV 2.0). For browser-based solutions, section 11.5 of EN 301 549 must also be met.
  - EN 301 549 v3.2.1 contains only WCAG 2.1 levels A and AA. The next version (expected v4) will incorporate WCAG 2.2.
  - Missing information or non-applicability claims "können zum Ausschluss führen".
  - B-criteria for accessibility are recommended at **20–40% of the quality weighting**, with a minimum score threshold ("Mindestpunktzahl") so that cheap but inaccessible offers cannot win.
  - Further B-criteria: a keyboard concept beyond EN 301 549 9.2.1/11.2.1, WCAG AAA success criteria, usability per DIN EN ISO 9241-110/-112 (expert evaluation plus user tests including people with disabilities), and accessible manuals (HTML and PDF, full shortcut list).
  - Proof: "Selbstauskünfte und Selbstbewertungen (z. B. VPATs) ersetzen keinen Nachweis!" For standard software, proof must be given **before award**. Four model options: (1) independent test report as an A-criterion, (2) independent test report as a B-criterion following the BFIT-Bund quality guide for test reports, (3) testing by the contracting authority in a vendor-provided test environment with assistive technology (screen reader, magnifier, voice control), including use-case tests, (4) a roadmap ("Entwicklungspfad") with an independent report before delivery.
  - Roadmap scoring: 5 points if compliant at contract signature, then down to 0 points if later than 24 months. **Exclusion if any criterion cannot be met within 24 months.** Late delivery counts as a defect and a warranty case ("Mangel und Garantiefall").
  - Vendor accessibility documents often cover only WCAG/EN 301 549; statements on BITV 2.0 conformity are frequently missing.
  — [BFIT-Bund Textbausteine Kaufsoftware ohne Customizing (PDF)](https://publikationen.bfit-bund.de/textbausteine-vergabe-kaufsoftware-ohne-customizing/1.0/docs/Textbausteine-Vergabe-Kaufsoftware-ohne-Customizing.pdf); companion module for custom software development: [BFIT-Bund Textbausteine Softwareentwicklung](https://handreichungen.bfit-bund.de/textbausteine-vergabe-softwareentwicklung/1.0/docs/Textbausteine-Vergabe-Softwareentwicklung.pdf); [BFIT-Bund Leitfaden zum Vergabeprozess](https://handreichungen.bfit-bund.de/leitfaden-vergabeprozess/1.1/docs/leitfaden-zum-vergabeprozess.pdf); [BFIT-Bund quality criteria for test reports](https://handreichungen.bfit-bund.de/qualitaetskriterien-begutachtung-barrierefreiheit/2.0/docs/Qualitaetskriterien-Begutachtung-Barrierefreiheit.pdf)
- Several Länder declare BITV 2.0 applicable by reference (e.g. § 10 L-BGG BW, § 1 BayEGovV, § 13 BremBGG, HmbBITVO, § 13 LBGG SH). — [BFIT-Bund Textbausteine](https://publikationen.bfit-bund.de/textbausteine-vergabe-kaufsoftware-ohne-customizing/1.0/docs/Textbausteine-Vergabe-Kaufsoftware-ohne-Customizing.pdf)
- The NRW 2026 E-Akte tender requires training and e-learning to be accessible under "BITV NRW", and lists accessible training as a reference area. — [tendigo NRW tender](https://tendigo.de/ausschreibung/e-akte-d1f04d8ac1)

### Inferences
- A DMS vendor competing in 2026 needs a current, version-specific **independent EN 301 549 / BITV 2.0 test report** for its web client, plus an accessibility statement and an improvement roadmap. A VPAT alone is insufficient under federal guidance.
- Accessibility is now one of the few NFRs that federal guidance explicitly recommends weighting heavily (20–40% of the quality score). That makes it a real differentiator, not just a checkbox.
- Vendors should prepare for WCAG 2.2 via EN 301 549 v4.

### Gaps
- No data was found on how many E-Akte tenders actually apply accessibility as an A-criterion versus a B-criterion.
- No source covered how the Barrierefreiheitsstärkungsgesetz (BFSG, in force since June 2025) interacts with B2G DMS procurement. It mainly targets B2C products and services, so its relevance is likely indirect.

## 3. Operating model & digital sovereignty (DVS, ZenDiS, openDesk, open source, exit, data location, hosting, multi-tenancy)

### Takeaway
Sovereignty shows up in tenders as requirements for open standards and interfaces, for integration with openDesk, for container/Kubernetes deployability (the Deutsche Verwaltungscloud-Strategie, DVS), for on-prem or hosting at a public IT service provider, and for large-scale multi-tenancy. A statutory open-source priority exists in some Länder (Schleswig-Holstein, Thüringen) but not in federal procurement law. The federal Vergabebeschleunigungsgesetz (in force 1 July 2026) did not add an open-source-by-default rule despite lobbying for one. With EVB-IT 2026, OSS is now systematically built into the federal contract models.

### Cited Findings
- **NRW 2026 E-Akte tender**:
  - Hosting is on-premises in the state's own infrastructure (state IT service provider, police IT). Deployment is on VMs, with container/Kubernetes support planned.
  - Required: open-source integration, a connection to **openDesk**, and open standards and interfaces.
  - Geo-redundancy with failover data centres at least 100 km apart.
  - Multi-tenancy: at least 25 tenants and at least 25,000 users per system.
  - Cloud capability within 3 years.
  — [tendigo NRW tender](https://tendigo.de/ausschreibung/e-akte-d1f04d8ac1)
- **Deutsche Verwaltungscloud-Strategie (DVS)**: the IT-Planungsrat adopted the strategy (Beschluss 2020/54) and its target architecture framework ("Rahmenwerk Zielarchitektur"): v1.0 in 2021, and v2.5.5 dated 09.10.2023 (Beschluss 2023/50), with a container standards chapter (5.4.4 in the 2023 version). — [IT-PLR Beschluss 2020/54](https://www.IT-Planungsrat.de/fileadmin/beschluesse/2020/Beschluss2020-54_Deutsche_Verwaltungscloud_Strategie.pdf); [DVS Rahmenwerk v2.5.5](https://it-planungsrat.de/fileadmin/it-planungsrat/foederale-zusammenarbeit/Gremien/AG_Cloud/20231009_DVS-Rahmenwerk_Zielarchitektur_v2.5.5.pdf); [Beschluss 2023/50](https://it-planungsrat.de/fileadmin/beschluesse/2023/Beschluss2023-50_DVC_Zielarchitektur.pdf)
- The DVC Architekturboard adopted "Grundthesen zur Deutschen Verwaltungscloud" on 7 Nov 2024. They cover a Cloud Service Portal and Kubernetes-as-a-Service offerings. — [FITKO Grundthesen DVC](https://fitko.de/fileadmin/fitko/projektmanagement/dvc/Grundthesen_zur_Deutschen_Verwaltungscloud.pdf)
- Container technology orchestrated by Kubernetes is described as the core technical standard of the DVS, with portability between providers as a goal. These are secondary, vendor-authored sources. — [ayedo article](https://ayedo.de/en/posts/deutsche-verwaltungscloud-kubernetes-container-devops/)
- **openDesk**: developed by ZenDiS (Zentrum für Digitale Souveränität der Öffentlichen Verwaltung) and launched on the market in October 2024. ZenDiS acts as portfolio manager with an "Approved Sovereign Service Provider" partner programme. In 2026, German social insurers piloted openDesk as an emergency workplace. — [Deutsche Rentenversicherung press release 21.07.2026](https://www.deutsche-rentenversicherung.de/Bund/DE/Presse/Pressemitteilungen/pressemitteilungen_aktuell/2026/2026-07-21-ckki-zendis-opendesk.html); [openDesk](https://www.opendesk.eu/); [ZenDiS (Wikipedia)](https://en.wikipedia.org/wiki/ZenDiS)
- A ZenDiS-related presentation describes connecting openDesk to specialist applications such as the E-Akte via interfaces and APIs. No finished standard E-Akte integration was evidenced. — [SLAC 2024 presentation](https://www.heinlein-support.de/sites/default/files/media/documents/2024-05/SLAC2024_Digitale_Souver%C3%A4nit%C3%A4t_der_%C3%96ffentlichen_Verwaltung_st%C3%A4rken_Andreas_Reckert_Lodde1.pdf)
- **Open-source priority in law**: Schleswig-Holstein anchors OSS priority in its EGovG (§ 7). Thüringen has it in its EGovG (§ 4) and its Vergabegesetz, the latter described as the first such state rule. A 2023 report for the federal administration examined priority procurement of OSS. — [Vergabeblog 25.05.2023](https://vergabeblog.de/2023-05-25/gutachten-zur-vorrangigen-beschaffung-von-open-source-software-durch-die-bundesverwaltung/?print=print). The CDU sought to remove the Thüringen procurement-law priority; the outcome is unconfirmed. — [netzpolitik.org](https://netzpolitik.org/?p=419941)
- The OSB Alliance urged an "Open Source by Default" rule (e.g. in § 97 GWB, modelled on § 16a EGovG and § 4 OZG) in the federal procurement acceleration bill (BT-Drs. 21/1934, cabinet draft 6 Aug 2025). — [OSBA statement, Lobbyregister](https://www.lobbyregister.bundestag.de/media/fb/64/689838/Stellungnahme-Gutachten-SG2602040024.pdf)
- The **Vergabebeschleunigungsgesetz** was passed by the Bundestag on 23 Apr 2026, published as BGBl. 2026 I Nr. 137, and has been in force since **1 July 2026**. Relevant changes: direct awards up to EUR 50,000; Wettbewerbsregister queries mandatory only from EUR 50,000; a sofortige Beschwerde against Vergabekammer decisions no longer has suspensive effect. No open-source provision in the enacted law was found. — [Heuking 22.06.2026](https://www.heuking.de/de/news-events/newsletter-fachbeitraege/artikel/vergabebeschleunigungsgesetz-gilt-ab-01072026.html); [Bundestag text archive kw17](https://www.bundestag.de/dokumente/textarchiv/2026/kw17-de-vergaben-1166782); [IHK Schwerin](https://www.ihk.de/schwerin/recht/aktuelles/vergabebeschleunigungsgesetz-ab-01-07-2026-7060088)
- The EVB-IT 2026 model contracts "integrieren OSS erstmals systematisch" (per a law-firm publication, April 2026). — [Luther, EVB-IT Vertragsmuster 2026 (PDF, access blocked; content quoted via search snippet)](https://www.luther-lawfirm.com/fileadmin/user_upload/NF_EVB-IT_Vertragsmuster_2026.pdf); [IT-Recht-Kanzlei on the EVB-IT reform](https://www.it-recht-kanzlei.de/evb-it-umfassend-%C3%BCberarbeitet.html)
- A practice guide for tendering the implementation and operation of open-source software exists for municipalities (Smart City dialogue). — [Praxisleitfaden OSS (Smart City Dialog)](https://www.smart-city-dialog.de/system/files/media/7105/1788375637/Praxisleitfaden%20-%20Ausschreibung%20Implementierung%20und%20Betrieb%20von%20Open%20Source%20Software.pdf)

### Inferences
- The realistic 2026 operating profile for a large Land or federal E-Akte: runs on-prem at a public IT service provider; container-ready (Kubernetes/Helm) with a roadmap to the DVC; geo-redundant; multi-tenant in BSI-compliant fashion (≥25 tenants as in NRW); offline-capable core; integrable with openDesk; cloud option as roadmap.
- OSS is a preference or award factor (and a statutory priority in SH, and possibly TH), not a general exclusion criterion. Proprietary products remain eligible, but OSS components, open interfaces and exit capability earn points.
- Exit/portability requirements are most likely expressed through xdomea export (see section 6) and EVB-IT clauses rather than separate certifications.

### Gaps
- No tender text was found with explicit data-location clauses ("Datenverarbeitung ausschließlich in Deutschland/EU") for E-Akte SaaS. Such clauses are likely common but were not evidenced here.
- No openCode-specific procurement obligations (e.g. a duty to publish code on openCode) were evidenced in DMS tenders.
- Concrete exit clauses (data return formats, transition periods) in E-Akte contracts were not found.
- "Public Money, Public Code" as a binding tender clause was not evidenced.

## 4. Contracts (EVB-IT types, licensing, SLA, support, updates, escrow)

### Takeaway
German DMS procurements use EVB-IT models: **System/Systemlieferung** for implementation projects, **Überlassung Typ A** plus **Pflege S** for licences and maintenance, and **EVB-IT Cloud** (since March 2022) for SaaS. All except Cloud and a few others were substantially revised effective **1 March 2026**, adding OSS, SBOM, outage classes ("Störungsklassen") and reaction/recovery-time rules. Large states increasingly buy **perpetual, unlimited state-wide licences** ("unbefristete Landeslizenz") rather than named-user licences. SLAs of 99.9% availability with tiered reaction and recovery times are the norm in large tenders.

### Cited Findings
- **EVB-IT Cloud**: available since 02.03.2022 as Cloud-Vertrag, Cloud-AGB and a criteria catalogue for cloud services, explicitly covering SaaS, PaaS, IaaS and Managed Cloud Services. Adopted via IT-Planungsrat Beschluss 2022/01. — [IT-PLR Beschluss 2022-01 AGB](https://www.IT-Planungsrat.de/fileadmin/beschluesse/2022/Beschluss2022-01_AGB.pdf); [Beschluss 2022-01 Vertrag](https://www.IT-Planungsrat.de/fileadmin/beschluesse/2022/Beschluss2022-01_Vertrag.pdf); [btl-recht](https://www.btl-recht.de/blog/evb-it-cloud-vertrag/); [IT-Recht-Kanzlei EVB-IT Cloud](https://www.it-recht-kanzlei.de/EVBIT/11/EVB-IT_Cloud.html)
- A Saxon e-government tender attaches the EVB-IT Cloud-Vertrag as an annex, showing real use. — [Sachsen Anlage 5 EVB-IT Cloud-Vertrag](https://www.egovernment.sachsen.de/download/Anlage_5_EVB-IT_Cloud-Vertrag.pdf)
- **EVB-IT 2026**: comprehensive revision effective 01.03.2026, covering 8 of 11 EVB-IT contracts. EVB-IT Cloud was only formally adjusted, with a broader revision announced for 2026/2027. EVB-IT Überlassung Typ B and EVB-IT Instandhaltung were not revised. — [IT-Recht-Kanzlei, EVB-IT umfassend überarbeitet](https://www.it-recht-kanzlei.de/evb-it-umfassend-%C3%BCberarbeitet.html); [IT-Recht-Kanzlei EVB-IT Cloud](https://www.it-recht-kanzlei.de/EVBIT/11/EVB-IT_Cloud.html)
  - EVB-IT System 2026 includes system creation, system components, OSS, SBOM, rights of use ("Nutzungsrechte"), documentation, acceptance ("Abnahme"), "Störungsklassen", and reaction and recovery times. — [IT-Recht-Kanzlei EVB-IT System](https://www.it-recht-kanzlei.de/EVBIT/6/EVB-IT_System.html)
  - EVB-IT Pflege S 2026 covers OSS, SBOM, new program versions ("neue Programmstände"), Störungsklassen, reaction/recovery times, hotline, documentation, data protection, confidentiality and IT security. — [IT-Recht-Kanzlei EVB-IT Pflege S](https://www.it-recht-kanzlei.de/EVBIT/4/EVB-IT_Pflege_S.html)
  - EVB-IT Überlassung Typ A 2026 was adapted to the new Basis-EVB-IT. — [IT-Recht-Kanzlei Überlassung Typ A](https://www.it-recht-kanzlei.de/EVBIT/8/EVB-IT_Ueberlassung_Typ_A.html)
- In Sep/Oct 2024 the BMI and Bitkom agreed a new **EVB-IT Rahmenvereinbarung** (framework agreement model) for public IT procurement. — [Bitkom press release](https://www.bitkom.org/Presse/Presseinformation/IT-Beschaffung-Bundesinnenministerium-und-Bitkom-einigen-sich-auf-einheitlichen-Rahmenvertrag); [GvW blog Oct 2024](https://www.gvw.com/aktuelles/blog/detail/die-neue-evb-it-rahmenvereinbarung)
- EVB-IT are part of the procurement documents under § 29 VgV. — [kommunal.de Rechtstipp](https://kommunal.de/i-cloud-kommunen-rechtstipp)
- **NRW 2026 E-Akte tender** contract terms:
  - Licensing: a "unbefristete Kauflizenz" (perpetual purchase licence) and an **unlimited state licence for up to ~90,000 users in ~250 authorities**.
  - Warranty: 24 months from final acceptance. Long-term support: ≥24 months per delivered version. Initial adaptation: within 12 months.
  - SLA: availability ≥99.9% per calendar year, 24/7 excluding planned maintenance.
  - Reaction/recovery times: **1 h / 4 h** for operation-blocking incidents ("betriebsverhindernd"), **2 h / 8 h** for operation-hindering ones ("betriebsbehindernd"), **4 h / 32 h** for minor ones.
  - Mass performance: up to 4 hours for 3,000 files, 9,000 processes and 10,000 documents.
  - Scope includes third-level support and maintenance.
  - The bidder's own terms are excluded unless expressly agreed.
  — [tendigo NRW tender](https://tendigo.de/ausschreibung/e-akte-d1f04d8ac1)
- NRW liability insurance demanded: at least €10M per personal-injury claim and €3M per property or financial loss, with the annual cap at twice those amounts. — [tendigo NRW tender](https://tendigo.de/ausschreibung/e-akte-d1f04d8ac1)
- The federal "Basisdienst E-Akte/DMS" was contracted as a contract bundle: a "Mantelvertrag" between the BMI (represented by the Beschaffungsamt, on behalf of ITZBund), with a project contract for installation at ITZBund plus framework contracts for pilots and roll-out to further federal authorities (phase 3). — [Mantelvertrag via FragDenStaat](https://media.frag-den-staat.de/files/foi/546996/20201109_20181212_Mantelvertrag_Gezeichnet_FINAL_markiert_AL.pdf)

### Inferences
- Vendors whose licence model only supports named or concurrent users risk being uncompetitive in large Land tenders that ask for a flat "Landeslizenz". Municipal tenders were not evidenced here but plausibly still use user-based or inhabitant-based models.
- The 1h/4h response/restore SLA for critical incidents is a demanding benchmark for on-prem software in which the vendor delivers only third-level support. Contracts split responsibilities between the vendor and the operating public IT service provider.
- Expect SBOM, OSS licence lists and defined Störungsklassen in every EVB-IT-2026-based contract.

### Gaps
- No evidence was found on escrow ("Quellcodehinterlegung") clauses in recent E-Akte contracts.
- No evidence was found on support-language requirements (German is presumably required, but not quoted).
- No data was found on inhabitant-based ("einwohnerbasiert") licensing for municipalities in 2023–2026 tenders.
- The detailed liability caps of EVB-IT 2026 could not be read (law-firm PDF blocked).

## 5. Award (price/quality weighting, PoC/Teststellung, references, turnover, UfAB)

### Takeaway
UfAB 2018 remains the federal methodology. It offers three evaluation methods: "reine Preiswertung", "einfache Richtwertmethode" (score per price, Z = L/P) and "erweiterte Richtwertmethode". Criteria are split into A-criteria (mandatory, exclusion if failed) and B-criteria (scored, typically 0–5 points times a weight). Observed DMS tenders weight price between **40% and 60%**. Presentations or feedback meetings are used as scored quality elements. References (typically 3 comparable projects in 3 years), turnover statements and insurance are standard suitability criteria.

### Cited Findings
- **UfAB 2018** (published by the Zentralstelle für IT-Beschaffung at the Beschaffungsamt des BMI; available via cio.bund.de) keeps three methods: "reine Preiswertung" (formerly "vereinfachte Preis-Leistungs-Methode"), "einfache Richtwertmethode" and "erweiterte Richtwertmethode". The median and reference methods of UfAB VI were dropped. — [cosinex blog 09.05.2018](https://blog.cosinex.de/2018/05/09/ufab-2018-veroeffentlicht-weniger-bewertungsmethoden/)
- In the einfache Richtwertmethode Z = L/P (performance points divided by price). This is commonly read as an implicit 50/50 weighting, though that reading is disputed. A weighted Richtwertmethode is recommended where price and performance should be weighted differently. In the erweiterte Richtwertmethode the offer with the highest score serves as the baseline. — [cosinex blog UfAB tag](https://blog.cosinex.de/tag/ufab/); [Vergabeblog](https://vergabeblog.de/?p=40503)
- The e-procurement tool documentation for UfAB 2018 schemes shows A- and B-criteria mixed in groups (A 1.1, B 1.1) with weighting points at the top level. — [AI Vergabemanager manual, UfAB](https://vergabemanager.had.de/OnlineManual/AI-VM_Benutzerhandbuch/site/English_Version/AI-VM-Benutzerhandbuch/leistungsverzeichnis/ufab.html)
- BFIT-Bund's model texts define A-criteria as requirements an offer "in jedem Fall erfüllen muss" (otherwise excluded from award), and B-criteria as scored on 0–5 points, weighted in the overall price/performance evaluation (citing § 127 GWB, § 58 VgV). — [BFIT-Bund Textbausteine](https://publikationen.bfit-bund.de/textbausteine-vergabe-kaufsoftware-ohne-customizing/1.0/docs/Textbausteine-Vergabe-Kaufsoftware-ohne-Customizing.pdf)
- **NRW 2026 E-Akte tender**:
  - Procedure: "Verhandlungsverfahren mit Teilnahmewettbewerb" (two stages).
  - Provisional weighting: **price 60%, quality 40%**, with quality sub-criteria disclosed only after the participation stage.
  - References: ≥3 comparable projects in the last 3 years, used for ranking candidates. Reference areas include E-Akte roll-out, specialist-procedure integration, migration from the legacy DMS, high availability, 20,000+ users, change management and accessible training.
  - Turnover declarations for 2022–2025, both total and for comparable administrative-digitalisation services, plus average headcount.
  — [tendigo NRW tender](https://tendigo.de/ausschreibung/e-akte-d1f04d8ac1)
- **Bavarian DMS tender (Sept 2025, procedure 2025000015)**: price 40%, performance 60%. Half of the performance score comes from the evaluated service catalogue and half from a **feedback meeting ("Feedbackgespräch")**. (Reported via search summary; the source page later became unavailable.) — [evergabe.bayern.de award criteria](https://www.evergabe.bayern.de/evergabe.bieter/api/supplier/external/subproject/073dd993-8751-4f73-b7f4-665a161b5b1b/awardcriteria)
- Another Bavarian IT tender used a criteria catalogue with performance criteria flagged as exclusion criteria and best price/performance at **50:50**. — [evergabe.bayern.de award criteria (other tender)](https://www.evergabe.bayern.de/evergabe.bieter/api/supplier/external/subproject/e2b5f67d-3324-48a1-bf69-badd60250f33/awardcriteria)
- OLG Frankfurt, 9 Oct 2025 (11 Verg 3/25), concerned a tender with price 40% / quality 60%. Not confirmed to be a DMS tender. — [OLG Frankfurt decision PDF](https://www.heuking.de/fileadmin/Aktuelles/OLG_Frankfurt_09.10.2025_11_Verg_3-25_1593.pdf)
- Under the Vergabebeschleunigungsgesetz (since 1 July 2026), direct awards are possible up to EUR 50,000. That covers small municipal DMS add-ons, but not E-Akte platforms. — [Heuking](https://www.heuking.de/de/news-events/newsletter-fachbeitraege/artikel/vergabebeschleunigungsgesetz-gilt-ab-01072026.html)

### Inferences
- The price share in E-Akte tenders is not low (40–60%). Vendors cannot win on quality alone, but quality differentiators (accessibility, presentation, references) decide close races.
- Large tenders use negotiated procedures with pre-qualification, where references and turnover act as the first filter. New entrants without 20,000+ user references or administrative-digitalisation turnover are at a structural disadvantage.
- Presentations, feedback meetings and test-environment access (also demanded for accessibility testing) function as de facto proofs of concept.

### Gaps
- No E-Akte tender explicitly titled "Teststellung" with a defined PoC scoring was retrieved.
- No firm minimum-turnover thresholds (euro amounts) were evidenced; NRW asks for declarations, not thresholds.
- No statistical distribution of price/quality weightings across DMS tenders was found.
- No evidence was found that UfAB has been replaced by a newer edition after 2018. It is assumed still current, but unverified.

## 6. Procurement vehicles (framework agreements)

### Takeaway
Federal E-Akte procurement was centralised in the "Basisdienst E-Akte/DMS", run via ITZBund with a Beschaffungsamt-BMI Mantelvertrag plus framework contracts for roll-out to authorities. Large Länder tender state-wide licences (e.g. NRW 2026). This concentrates demand into few, very large awards with long lock-in.

### Cited Findings
- Federal Basisdienst E-Akte/DMS: Mantelvertrag between BMI/Beschaffungsamt and the contractor on behalf of ITZBund, comprising a project contract for installation at ITZBund and framework agreements ("Rahmenverträge") for piloting and installation at further federal authorities. — [Mantelvertrag (FragDenStaat)](https://media.frag-den-staat.de/files/foi/546996/20201109_20181212_Mantelvertrag_Gezeichnet_FINAL_markiert_AL.pdf)
- A separate federal BMI project framework contract for introducing E-Akte and IT-supported case handling (24 months, ~EUR 12 million) was reported. — [Computerwoche](https://www.computerwoche.de/article/2650750/it-projektvertrag-vergeben.html)
- ITZBund issued further 2025/2026 tenders around the E-Akte ecosystem on TED (e.g. a workflow/form engine). — [TED notice 289487-2026](https://ted.europa.eu/en/notice/289487-2026/pdf)
- NRW 2026: a single state-wide award covering software, customising, migration, roll-out, training and maintenance for ~250 authorities. — [tendigo NRW tender](https://tendigo.de/ausschreibung/e-akte-d1f04d8ac1)
- The BMI–Bitkom EVB-IT Rahmenvereinbarung (2024) standardises framework agreements for public IT procurement. — [GvW](https://www.gvw.com/aktuelles/blog/detail/die-neue-evb-it-rahmenvereinbarung)

### Inferences
- For vendors, entry points are (a) winning or subcontracting under the few central federal or Land awards, (b) being onboarded by public IT service providers (Dataport-type, AKDB-type, state IT) that resell or operate for many authorities, or (c) municipal tenders. Multi-tenancy and shared-service-provider operability are prerequisites for (b).

### Gaps
- No source was retrieved on current Kaufhaus des Bundes call-off options for E-Akte/DMS, or on Dataport/AKDB-type framework agreements for DMS. Not evidenced; a portal search with registration is needed.
- No information was found on DigitalService of the federal government as a DMS procurement vehicle (it appears to be a development agency rather than a procurement vehicle, but this is unverified).

## 7. Non-functional integration & interoperability (XÖV, xdomea, XJustiz, OSCI/XTA, SSO, monitoring)

### Takeaway
xdomea import/export (and XJustiz for justice-related flows) is a standard, frequently mandatory interoperability requirement for E-Akte. Open interfaces and APIs, openDesk connectivity and integration with specialist procedures ("Fachverfahren") are expected. Concrete SSO and monitoring requirements were not evidenced in retrieved tender texts.

### Cited Findings
- The NRW 2026 E-Akte tender requires import/export under the XÖV standards **xdomea and XJustiz**, integration with specialist procedures and an "E-Laufmappe" (electronic circulation folder), open standards/interfaces, and an automated migration tool from the legacy DMS within the state IT environment. Optional AI functions are included at the client's request. — [beschaffungsmarkt-office Los-ID 3184402](https://www.beschaffungsmarkt-office.de/oeffentliche_ausschreibung_vobvol_details_40219_Duesseldorf_E_Akte_3184402.html); [tendigo NRW tender](https://tendigo.de/ausschreibung/e-akte-d1f04d8ac1)
- openDesk is designed to connect to specialist applications such as the E-Akte via interfaces/APIs. Its identity and portal layer is part of the suite. — [SLAC 2024 presentation](https://www.heinlein-support.de/sites/default/files/media/documents/2024-05/SLAC2024_Digitale_Souver%C3%A4nit%C3%A4t_der_%C3%96ffentlichen_Verwaltung_st%C3%A4rken_Andreas_Reckert_Lodde1.pdf); [openDesk partner flyer](https://opendesk.eu/downloads/openDesk_Flyer_Partner_Digital.pdf)
- The OKeVA (federal organisational concept for electronic administrative work) is the functional reference model for E-Akte, and vendors position their products against it. — [OKeVA Glossar](https://www.digitale-verwaltung.de/SharedDocs/downloads/Webs/DV/DE/PDFs/OKeVA-Glossar.pdf?__blob=publicationFile&v=2)

### Inferences
- xdomea export also functions as the de facto exit/portability mechanism. It doubles as a sovereignty requirement.
- openDesk integration implies SSO against the openDesk identity layer (Keycloak/OIDC-based). Vendors should support OIDC/SAML. This is inferred; no tender quote was found.

### Gaps
- No retrieved tender text quotes specific SSO protocols (SAML/OIDC/Kerberos/AD), logging/monitoring interfaces (syslog, SIEM, Prometheus), OSCI/XTA transport, FIM or XRechnung requirements for a DMS. These are likely present in full Leistungsbeschreibungen, which were not accessible.
