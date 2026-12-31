import unittest
from base_plugin import HookFilter as F, HookFilterData
from method_hooks import MethodHookParam

class HookDescriptors(unittest.TestCase):
    def setUp(self):
        self.p = MethodHookParam(None,None,[True,0,'abc',None])

    def test_sdk_fields(self):
        self.assertEqual(F.RESULT_IS_NULL.filter_data.filter_type,'result_is_null')
        self.assertEqual(F.ArgumentEqual(2,'abc').arg_index,2)
        self.assertTrue(HookFilterData('argument_equal',2,object='abc')(self.p))
        self.assertTrue(F.ArgumentIsTrue(0)(self.p))
        self.assertFalse(F.ArgumentIsFalse(1)(self.p))
        self.assertTrue(F.ArgumentIsNull(3)(self.p))

    def test_overload(self):
        self.assertFalse(F.ArgumentIsNull(-1)(self.p))
        self.assertTrue(F.Or(F.ArgumentNotNull(8),F.ArgumentIsInstanceOf(2,str))(self.p))
        self.assertFalse(F.ArgumentNotEqual(5,None)(self.p))

    def test_condition(self):
        self.assertTrue(F.Condition('!param.hasThrowable() && param.getThrowable() == null')(self.p))
        with self.assertRaises(ValueError):
            F.Condition('param.getThrowable().anything()')

    def test_result(self):
        self.assertTrue(F.RESULT_IS_NULL(self.p))
        self.p.setResult(False)
        self.assertTrue(F.RESULT_IS_FALSE(self.p))
        self.assertTrue(F.ResultIsInstanceOf(bool)(self.p))
        self.assertTrue(F.ResultNotEqual(None)(self.p))
