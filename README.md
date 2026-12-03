US CMS Open Payments Pharma and Medical Device Extractor

Extract official US Physician Payments Sunshine Act records directly from the Centers for Medicare and Medicaid Services (CMS) Open Payments public REST API. Covers General Payments (consulting, speaker fees, travel, food, royalties), Research Payments (clinical trials with NCT IDs), and Physician Ownership and Investment Interests across 16+ million annual records from 1,800+ pharmaceutical and medical device manufacturers. Built for pharma KOL discovery, life-sciences commercial intelligence, healthcare compliance auditing, medical device sales targeting, and legal due diligence.

Key Features

1. Automatic Latest-Year Dataset Resolution: Dynamically discovers the newest published CMS Open Payments dataset UUIDs via the official CMS Metastore API, supporting 2025, 2024, 2023, 2022, and 2021 program years across General, Research, and Ownership ledgers.
2. Precision Server-Side Filtering + Exact USD Ranking: Filter directly on CMS servers by pharmaceutical or device manufacturer name, US state, city, physician last name, teaching hospital, medical specialty, drug or device product name, nature of payment, or exact 10-digit physician NPI numbers, then apply exact floating-point USD thresholds and sorting.
3. Structured Product & Clinical Trial Extraction: Unpacks up to 5 associated drug, biologic, or medical device products per record (names, therapeutic areas, NDC codes, device PDIs) plus ClinicalTrials.gov NCT identifiers on research payments.
4. Fast, Proxy-Free, and Zero API Keys: Queries official CMS DKAN JSON endpoints directly with zero API keys, zero login walls, and minimal compute cost.

Common Use Cases

1. Pharma & MedTech KOL Mapping: Identify top-paid specialists by medical specialty, state, and competitor drug or device product to map Key Opinion Leaders and speaker bureaus.
2. Healthcare Compliance & NPI Screening: Batch-screen exact 10-digit physician NPI numbers (pairable with NPPES NPI registries) for manufacturer financial relationships and ownership stakes.
3. Competitive Commercial Intelligence: Track how rival pharmaceutical and medical device manufacturers allocate consulting, speaking, and clinical research budgets across geographies and teaching hospitals.

Output Fields

Each exported record includes: recordId, programYear, paymentType, paymentDate, publicationDate, amountUsd, investmentValueUsd, numberOfPayments, manufacturerName, manufacturerId, manufacturerState, manufacturerCountry, recipientType, recipientName, recipientProfileId, recipientNpi, recipientPrimaryType, specialty, teachingHospitalName, teachingHospitalCcn, noncoveredRecipientEntity, recipientAddress, recipientCity, recipientState, recipientZipCode, recipientCountry, natureOfPayment, formOfPayment, interestHeldBy, relatedProductIndicator, primaryProductName, primaryTherapeuticArea, primaryNdcCode, products, studyName, clinicalTrialsNctId, clinicalTrialsUrl, disputeStatus, contextualInformation, datasetId, openPaymentsProfileUrl.
