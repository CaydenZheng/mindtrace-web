"""Control matching, evidence validation and honest missing-result reporting."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from autorubric_binary import JUDGE_INSTRUCTION
from autorubric_single import SINGLE_INSTRUCTION, layout_plan, layout_report, validate_single
from autorubric_jobs import collect_results, execute, job, validate_result, result_decision
from autorubric_select import seal
from review import digest


def sources():
    rule={'text':'不预设亲历。','when':'提及活动。','abstain':'不涉及活动。',
          'check':'核对谈论与参与。','pass_when':'只是谈论。','fail_when':'假定参与。',
          'insufficient_when':'指代不明。'}
    data={'pending_author':False,'pairs':[{'pair_id':'p1','rule_id':'r1','group':'g1',
        'input':'今天谈到露营。','a':'谈到了什么？','b':'露营时发生了什么？',
        'targets':{'a':'pass','b':'fail'},'secret_label_reason':'must-not-send'}]}
    tasks=[]
    for order in ('ab','ba'):
        p=data['pairs'][0]
        t=job('judge_binary',{'input':{'content':p['input']},'left':p[order[0]],'right':p[order[1]],
            'rules':[rule],'task_context':'反思任务','label_unit':'single_question'})
        tasks.append({**t,'task_id':digest([t['job_id'],order]),'pair_id':'p1','order':order})
    parent=seal({'stage':'rulecard_diagnostic','role':'development','allowed_uses':['rubric_learning'],
        'protocol':'binary','dataset_id':digest(data),'rulecards_id':'fixed-rules','jobs':tasks},'plan_id')
    return parent,data


class SingleTests(unittest.TestCase):
    def test_matched_controls_do_not_change_and_single_never_contains_sibling(self):
        parent,data=sources();plan=layout_plan(parent,data,['p1'])
        self.assertEqual(len(plan['jobs']),12)
        self.assertEqual(len({t['task_id'] for t in plan['jobs']}),12)
        controls={t['job_id'] for t in parent['jobs']}
        for t in plan['jobs']:
            self.assertNotIn('must-not-send',json.dumps(t['payload']))
            if t['arm']=='paired':
                self.assertIn(t['job_id'],controls)
            else:
                self.assertEqual(set(t['payload']),{'input','output','rules','task_context','label_unit'})
                self.assertEqual(t['payload']['output'],data['pairs'][0][t['original_side']])
                self.assertNotIn(data['pairs'][0]['b' if t['original_side']=='a' else 'a'],json.dumps(t['payload'],ensure_ascii=False))

    def test_single_preserves_semantic_instructions(self):
        for sentence in ('疑问句',):
            self.assertEqual(sentence in SINGLE_INSTRUCTION,sentence in JUDGE_INSTRUCTION)
        self.assertIn('必须检查问题的既定前提',SINGLE_INSTRUCTION)
        self.assertIn('同词出现不代表同义',SINGLE_INSTRUCTION)
        self.assertNotIn('"left"',SINGLE_INSTRUCTION)

    def test_validator_rejects_leaked_second_side_and_inconsistent_states(self):
        parent,data=sources();t=next(t for t in layout_plan(parent,data,['p1'])['jobs'] if t['arm']=='single')
        side={'applicability':'applies','verdict':'pass','source_quote':'谈到露营',
              'output_quote':t['payload']['output'],'reason':'grounded'}
        value={'assessments':[{'rule_index':0,'output':side}]}
        self.assertEqual(validate_single(t,value),value)
        changes=[('source_quote','not literal'),('output_quote',''),('verdict','left'),
                 ('applicability','not_applicable')]
        for key,val in changes:
            bad=deepcopy(value);bad['assessments'][0]['output'][key]=val
            with self.subTest(key=key),self.assertRaises(ValueError):validate_single(t,bad)
        bad=deepcopy(value);bad['assessments'][0]['right']=side
        with self.assertRaises(ValueError):validate_single(t,bad)
        bad=deepcopy(value);bad['assessments'][0]['output'].update(applicability='not_applicable',verdict=None)
        validate_single(t,bad)
        with self.assertRaises(ValueError):result_decision(t,value)

    def test_source_or_task_scope_drift_is_rejected(self):
        parent,data=sources();data['pairs'][0]['a']='changed'
        with self.assertRaises(ValueError):layout_plan(parent,data,['p1'])
        parent,data=sources()
        for ids in (['unknown'],['p1','p1']):
            with self.subTest(ids=ids),self.assertRaises(ValueError):layout_plan(parent,data,ids)

    def test_dry_end_to_end_and_missing_rows_keep_denominators(self):
        parent,data=sources();plan=layout_plan(parent,data,['p1'],repetitions=2)
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)
            state=execute(plan,output,mode='dry',max_provider_calls=8)
            self.assertEqual(state['new_live_provider_requests'],0)
            self.assertEqual(state['valid_tasks'],8)
            self.assertEqual(len(collect_results(plan,output)['items']),8)
            rows=[json.loads(p.read_text(encoding='utf-8')) for p in (output/'results').glob('*.json')]
            report=layout_report(plan,rows,data)
            self.assertEqual(len(report['details']),12)
            self.assertEqual(sum(c['matches'] for c in report['cells']),0)
            partial=layout_report(plan,rows[1:],data)
            self.assertEqual(len(partial['details']),12)
            self.assertTrue(any(d['prediction']=='missing' for d in partial['details']))
            with self.assertRaises(ValueError):layout_report(plan,rows+rows[:1],data)


if __name__=='__main__':unittest.main()
