# SPDX-License-Identifier: GPL-3.0-only
import unittest

from engine import rsz
from make_rule import make_rule
from test_public import KIND, SCENE, rule, scene


class RuleGenerator(unittest.TestCase):
    def setUp(self):
        self.refs = {SCENE: {"layout": rsz(scene(10))[0], "types": [str(KIND)]}}

    def test_only_signature_changed(self):
        self.assertEqual(make_rule(SCENE, scene(10), scene(20), self.refs), {SCENE: rule()})

    def test_rejects_changed_layout(self):
        with self.assertRaises(ValueError):
            make_rule(SCENE, scene(10), scene(20, b"drift"), self.refs)

    def test_rejects_noop_and_missing_reference(self):
        for refs in (self.refs, {}):
            with self.assertRaises(ValueError):
                make_rule(SCENE, scene(10), scene(10), refs)
