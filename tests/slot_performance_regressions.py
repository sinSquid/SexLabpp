"""Exercise the production legacy slot scripts with the repository's Papyrus stand-ins."""
import unittest

from full_review_papyrus_1111 import Array, NS, call


class ExpressionSlot:
    GOTTA_LOVE_PEOPLE_WHO_THINK_REGISTRATION_FUNCTIONS_ARE_JUST_DECORATION = "<registration marker>"

    def __init__(self, name):
        self.name = name
        self.writes = []
        self.manual_registrations = []

    @property
    def Registry(self):
        return self.name

    @Registry.setter
    def Registry(self, name):
        marker = self.GOTTA_LOVE_PEOPLE_WHO_THINK_REGISTRATION_FUNCTIONS_ARE_JUST_DECORATION
        if not self.name and name and name != marker:
            self.manual_registrations.append(name)
        self.writes.append(name)
        self.name = name


class SlotPerformance(unittest.TestCase):
    def test_refresh_only_rebinds_changed_profiles(self):
        original, changed, empty = map(ExpressionSlot, ('Alpha', 'Old', ''))
        aliases = Array([None, original, None, changed, empty])
        for iteration in range(2):
            call('sslExpressionSlots', 'SyncBackend', dict(
                GetAliases=lambda: aliases, GetAllProfileIDs=lambda: Array(['Alpha','Beta','Gamma'])))
            self.assertEqual(original.writes,[])
            for slot, expected in ((changed,'Beta'),(empty,'Gamma')):
                self.assertEqual(slot.writes,[slot.GOTTA_LOVE_PEOPLE_WHO_THINK_REGISTRATION_FUNCTIONS_ARE_JUST_DECORATION,expected])
                self.assertEqual(slot.manual_registrations,[])
            self.assertEqual([s.Registry for s in aliases if s],['Alpha','Beta','Gamma'])

    def test_legacy_pagination_uses_one_page_count(self):
        class Env(dict):
            direct_count_reads = 0
            def __getitem__(self,key):
                if key=='Slotted':
                    self.direct_count_reads += 1
                return super().__getitem__(key)

        arrays = NS(**{name:lambda n:Array([None]*n) for name in ('AnimationArray','ExpressionArray','VoiceArray')})
        for script in ('sslAnimationSlots','sslExpressionSlots','sslVoiceSlots'):
            for count, page_size, page in ((0,3,1),(4,2,1),(4,2,2),(4,2,3),(5,2,3),(5,2,4),
                                            (5,2,0),(5,0,2),(5,999,1)):
                with self.subTest(script=script,count=count,page_size=page_size,page=page):
                    registered = Array(NS(Registered=True,id=i) for i in range(count))
                    # Expression pagination skips non-expression and unregistered aliases.
                    aliases = Array([None,NS(Registered=False),*registered]) if script=='sslExpressionSlots' else registered
                    width = min(128,max(1,page_size))
                    pages = (count+width-1)//width if script=='sslExpressionSlots' else count//width+1
                    lookups = []
                    def row(index):
                        self.assertIn(index,range(count))
                        return registered[index]
                    env = Env(page=page, perpage=page_size, Slotted=count,
                              SyncBackend=lambda:None,SyncBackEnd=lambda:None,GetAliases=lambda:aliases,GetNthAlias=row,GetBySlot=row,
                              PageCount=lambda n:lookups.append(n) or pages,
                              PapyrusUtil=NS(ClampInt=lambda n,lo,hi:min(hi,max(lo,n))), sslUtility=arrays)
                    output, _ = call(script,'GetSlots',env)
                    self.assertEqual(lookups,[width])
                    self.assertEqual(env.direct_count_reads,int(page in range(1,pages+1)))
                    expected = registered[(page-1)*width:page*width] if page in range(1,pages+1) else []
                    self.assertEqual(output,expected)

    def test_pages_stay_in_bounds_if_slots_changed(self):
        clamp = NS(ClampInt=lambda n, low, high: max(low, min(n, high)))
        def allocate(n):
            self.assertIn(n,range(3))
            return Array([None] * n)

        arrays = NS(VoiceArray=allocate, ExpressionArray=allocate, AnimationArray=allocate)
        for script in ('sslAnimationSlots', 'sslVoiceSlots', 'sslExpressionSlots'):
            for count, pages in ((1,2),(1,3),(5,2),(5,3)):
                with self.subTest(script=script, count=count, pages=pages):
                    registered = Array(NS(Registered=True, id=i) for i in range(count))
                    result, _ = call(script,'GetSlots',dict(page=2, perpage=2,
                        PageCount=lambda width:pages, Slotted=count, SyncBackend=lambda:None, SyncBackEnd=lambda:None,
                        GetAliases=lambda:registered, GetNthAlias=registered.__getitem__,
                        GetBySlot=registered.__getitem__, PapyrusUtil=clamp, sslUtility=arrays))
                    self.assertEqual(result,registered[2:4])

    def test_public_animation_slot_lookup_is_called_once_per_index(self):
        records = [NS(Enabled=True), None, NS(Enabled=False), NS(Enabled=True)]
        for filter_disabled in (True,False):
            visited=[]
            syncs=[]
            def get(index):
                visited.append(index)
                return records[index] or False
            result,_ = call('sslAnimationSlots','GetCount',
                            dict(IgnoreDisabled=filter_disabled,Slotted=len(records),GetNthAlias=get,
                                 SyncBackEnd=lambda: syncs.append(1)))
            self.assertEqual(len(syncs), int(filter_disabled))
            self.assertEqual(result,2 if filter_disabled else len(records))
            self.assertEqual(visited,[3,2,1,0] if filter_disabled else [])


if __name__=='__main__':
    unittest.main()
