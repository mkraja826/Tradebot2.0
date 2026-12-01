"""Read-only discovery must never grant service mutation authority."""
import subprocess
import unittest
from unittest.mock import patch
import service_inventory
import tb2_admin


class InventoryTests(unittest.TestCase):
    def test_discovery_is_scoped_and_never_returns_descriptions(self):
        output='\n'.join((
            'recover-btc-v3-demo.service loaded active running description private=value',
            'recover-gold-v2-mark-demo.service loaded active running Gold',
            'cloudflared.service loaded active running cloudflared --token hidden',
            'ssh.service loaded active running OpenSSH',
            'unrelated.service loaded active running unrelated'))
        with patch.object(service_inventory.subprocess,'run',return_value=subprocess.CompletedProcess([],0,output,'')) as run:
            result=service_inventory.inventory()
        self.assertEqual([r['unit'] for r in result['services']],
            ['recover-btc-v3-demo.service','recover-gold-v2-mark-demo.service','cloudflared.service'])
        self.assertNotIn('hidden',str(result));self.assertNotIn('private',str(result))
        self.assertNotIn('shell',run.call_args.kwargs)

    def test_discovered_service_is_readable_but_not_restartable(self):
        unit='recover-btc-v3-demo.service'
        with patch.object(tb2_admin,'SERVICES',()),patch.object(tb2_admin,'service_inventory',return_value={'services':[{'unit':unit}]}):
            self.assertEqual(tb2_admin.read_service(unit),unit)
            with self.assertRaises(ValueError):tb2_admin.restart_service(unit)
            with self.assertRaises(ValueError):tb2_admin.read_service('ssh.service')

    def test_inventory_failure_is_explicit(self):
        with patch.object(service_inventory.subprocess,'run',side_effect=subprocess.TimeoutExpired('systemctl',15)):
            result=tb2_admin.service_inventory()
        self.assertEqual(result['status'],'inventory_unavailable')


if __name__=='__main__':unittest.main()
