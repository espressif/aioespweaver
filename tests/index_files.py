# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Product files as a profile repository holds them, for the tests."""

from typing import Any

import yaml


def product_doc(
    vendor: str = "acme",
    product: str = "plug",
    label: str = "Acme Plug",
    model: str = "T1",
    labels: dict[str, str] | None = None,
    vendor_label: str | None = None,
    vendor_labels: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Return a small product document."""
    return {
        "version": 1,
        "vendor": vendor,
        **({"vendor_label": vendor_label} if vendor_label else {}),
        **({"vendor_labels": vendor_labels} if vendor_labels else {}),
        "product": product,
        "product_label": label,
        **({"product_labels": labels} if labels else {}),
        "model": model,
        "devices": [
            {
                "type": "esp.device.switch",
                "entities": [
                    {
                        "platform": "switch",
                        "name": "Switch",
                        "key": "state",
                        "attributes": {
                            "state": {
                                "param": "Power",
                                "data_type": "bool",
                                "properties": ["read", "write"],
                            }
                        },
                    }
                ],
            }
        ],
    }


def product_file(doc: dict[str, Any], group: str = "classic") -> tuple[str, str]:
    """Return the document as the file the repository would hold it in.

    Every product file is under its vendor's ``classic`` or ``neo`` directory.
    """
    path = f"vendors/{doc['vendor']}/{group}/{doc['product']}.yaml"
    return path, yaml.safe_dump(doc)
