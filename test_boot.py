import unittest
from boot import Journal, Desktop, replace

a,b = Desktop('A'),Desktop('B')
nas = Desktop('storage',kind='service')
all_items = {m.uuid:m for m in (a,b,nas)}

class PolicyTest(unittest.TestCase):
    def test_first_boot(self):
        self.assertIsNone(Journal().plan(all_items)[0])

    def test_last_focused_wins(self):
        state=Journal().focus(a).focus(b).focus(a).focus(nas).before_shutdown(all_items)
        self.assertEqual(state.recent,('A','B'))
        self.assertEqual(state.plan({'A':replace(a,state='off')})[0],'A')

    def test_stopped_guest(self):
        state=Journal().focus(a).focus(b).before_shutdown({'B':replace(b,state='off'),'A':a})
        self.assertEqual(state.plan(all_items)[0],'A')

    def test_recovery(self):
        state=Journal().focus(a)
        for inventory in ({}, {'A':replace(a,ready=False)}, {'A':replace(a,kind='service')}):
            self.assertIsNone(state.plan(inventory)[0])
        self.assertIsNone(state.plan(all_items,force_setup=True)[0])

    def test_boot_loop(self):
        _,pending=Journal().focus(a).plan(all_items)
        self.assertIsNone(pending.plan(all_items)[0])
        self.assertIsNone(pending.confirmed(b).plan(all_items)[0])
        self.assertEqual(pending.confirmed(a).plan(all_items)[0],'A')
