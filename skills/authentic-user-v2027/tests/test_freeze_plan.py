import sys
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import authentic_user as au
import freeze_plan as fp
import validation_prep as vp
import validation_workflow as vw
import test_validation_workflow as fixtures


class LocalFreeze(unittest.TestCase):
    def setUp(self):
        f=self.f=fixtures.ValidationWorkflowTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        self.inputs=f.root/'v5'
        self.judges=f.root/'private'
        self.catalog=f.root/'catalog.json'
        self.setup=f.root/'setup'
        self.run=f.root/'batch'
        self.review=f.root/'visibility.json'
        self.config=self.setup/'model-config.json'
        vp.build(f.fixture.profiles,self.inputs,self.judges,per_group=1,repeats=1,include_zero=True,
                 response_protocol='decision-bound-v5',comparison_kind=vp.MEMORY_COMPARISON)
        vw.save(self.catalog,{'models':[{'slug':'demo-gen'},{'slug':'demo-review'}]})

    def prepare(self):
        return fp.prepare(self.inputs,self.judges,self.catalog,'demo-gen','demo-review',self.setup)

    def visible(self):
        review=au.read_object(self.f.review_file)
        review.update(inputs_manifest_sha256=vw.digest(au.read_object(self.inputs/'manifest.json')))
        vw.save(self.review,review)

    def test_sources_and_hashes_without_calling_a_model_or_writing_consent(self):
        with patch('chatgpt_plan.PlanClient',side_effect=AssertionError('network is not needed')):
            meta=self.prepare()
            self.assertEqual((meta['generation_positions'],meta['review_batch_limit']),(16,4))
            self.assertTrue(meta['review_required'])
            self.assertFalse(meta['consent_recorded'])
            self.visible()
            frozen=fp.freeze(self.inputs,self.judges,self.config,self.review,self.run)
            self.assertEqual(frozen['source_count'],19)
            self.assertEqual(frozen['model_calls'],0)
            self.assertFalse(frozen['usage_or_billing_verified'])
            self.assertFalse((self.run/'consent.json').exists())
            self.assertFalse((self.run/'incoming').exists())
            config=au.read_object(self.config)
            self.assertEqual(fp.source_hashes(self.run/'frozen-sources'),config['transport']['execution_sources_sha256'])
            _,r,_,_=vw.load_run(self.run/'run')
            self.assertEqual(r['run_sha256'],frozen['run_sha256'])

    def test_catalogue_and_no_payment_switches(self):
        with self.assertRaises(au.InputError):
            fp.prepare(self.inputs,self.judges,self.catalog,'not-listed','demo-review',self.setup)
        self.assertFalse(self.setup.exists())
        self.prepare()
        self.visible()
        for name,field,value in (('retries','automatic_retries',1),('paid','billing_policy','alternate'),
                                 ('instructions','adapter_instructions','Injected')):
            value0=au.read_object(self.config)
            value0['transport'][field]=value
            path=self.f.root/(name+'.json')
            vw.save(path,value0)
            with self.assertRaises(au.InputError):
                fp.freeze(self.inputs,self.judges,path,self.review,self.run)
            self.assertFalse(self.run.exists())

    def test_reviews_are_not_fabricated_and_paths_are_separate(self):
        with self.assertRaises(au.InputError):
            fp.prepare(self.inputs,self.judges,self.catalog,'demo-gen','demo-review',self.judges/'unsafe')
        self.prepare()
        with self.assertRaises(au.InputError):
            fp.freeze(self.inputs,self.judges,self.config,self.setup/'visible-review.template.json',self.run)
        self.assertFalse((self.run/'run/run.json').exists())
        self.assertFalse((self.run/'frozen-sources').exists())
        self.assertFalse(self.run.exists())
        self.visible()
        self.assertEqual(fp.freeze(self.inputs,self.judges,self.config,self.review,self.run)['source_count'],19)

    def test_preserve_existing_and_partial_runs(self):
        self.prepare()
        self.visible()
        def interrupted(inputs,config,review,path):
            vw.new_dir(path)
            vw.save(path/'partial.json',{'started':True})
            raise OSError('interrupted')
        with patch('validation_workflow.freeze',side_effect=interrupted):
            with self.assertRaises(OSError):
                fp.freeze(self.inputs,self.judges,self.config,self.review,self.run)
        with self.assertRaises(au.InputError):
            fp.freeze(self.inputs,self.judges,self.config,self.review,self.run)
        self.assertEqual(au.read_object(self.run/'run/partial.json'),{'started':True})

    def test_wrong_legacy_protocol_cannot_enter_current_path(self):
        with self.assertRaises(au.InputError):
            fp.inspect_inputs(self.f.inputs,self.f.judges)


if __name__=='__main__':
    unittest.main()
