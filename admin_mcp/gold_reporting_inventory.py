"""Reporting artifact identities for the consolidated Admin bootstrap.

Data only. No changes to the Gold policy, installation or activation rights.
The owner must independently approve the exact Admin envelope and rollout.
"""

ARCHIVE_SHA256 = "ad9faa09ede9277560a16cf1589022685a2638a86ad98736b8739764f64514b1"
INVENTORY_SHA256 = "c60d90588d893a5d33a3b5be98a3a3d2891fd59722253ece365de5412efc0a4c"
REPORTING_FILES = {
    "reporting_v105/__init__.py": "2bec1ea73b6d55f2540418b973bad442bb1eadfa847a57a8b89a3be05bd97d96",
    "reporting_v105/analytics.py": "5a19b09e2ca4b8f1c3f1ee5d8e3bad5e71f61315269a283fb1d5537e3a1d5d2f",
    "reporting_v105/capture.py": "f475ae3f852807ff1ed01960b5fa7c0ea31005ccccc790199ffaa93de983beb6",
    "reporting_v105/contract.py": "91fc7990f2b02d84fc1a4558d95db93963bdeed70832cfc3b75b5867dc8f496a",
    "reporting_v105/dashboard.py": "2c4caa9dd9dd3a73a164414f75a204311f147d85cfebd40a53ff712875d5ef36",
    "reporting_v105/deploy/entry.py": "544c5e4ccf7098952b523f880dad2cbe1999bb83ca9c13a3e60f60c16d517de3",
    "reporting_v105/deploy/launch": "27e4591631ba1f780b305dc0cb0ea8c67c4e6f835c82d0e0c6b040a7a80a2a28",
    "reporting_v105/deploy/recover-gold-reporting.service": "839be3c1c196f5b33e81adbc878364437a81d65b24e70c92bba6c948ade5caba",
    "reporting_v105/deploy/recover-gold-reporting.timer": "743211588ab981680227fabf4360eb2ecee43b7e7a702d5c88ef512dcd1ac80b",
    "reporting_v105/deploy/recover-memory-comparison.service.d/gold.conf": "7ce4695eb32a92f1b28e2e653239d285dc76d55f74c1b18551b1a509e4fab589",
    "reporting_v105/deploy/recover-outcome-learning.service.d/gold.conf": "1fee41d4333ec531888f10e2b7f5a0127ae96686b361d9cdd71f9ec175df99b0",
    "reporting_v105/publish.py": "aaee1ee76f65ca85740554ad8ebcff1ec0a20d6028348720ee2bd78a05095925",
    "reporting_v105/research_job.py": "c13ec4526e469fe27ebb6bf613129874fddbaa998bd4966d7fd6fdc0b191064b",
    "static/assets/index-CTW6uZ7d.css": "d914923e0ce88e805fe96b1c6eb841b9b86b7e7399f103df1035a0df420386d9",
    "static/assets/index-CuIH4ryH.js": "6c15c8b3458ed371dd13938cdcd3d5c6a7f432ffe037d9fac1053bd49a2fe898",
    "static/index.html": "fd402bfdac92bd5a9a85d9281ebee032ab16c09f7284f3eefc4dfe318c45f6eb"
}
