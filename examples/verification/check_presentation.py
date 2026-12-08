"""Verify sample explanations and embedded images in saved projects."""
import json
import re

from examples.verification.paths import EURAMET_CG19_MODELS, EXAMPLES
from src.utils.project_io import read_project


def check():
    records=[]
    for area in ('ea402', 'gum', 'euramet'):
        for path in sorted((EXAMPLES/area/'projects').glob('*.cutp')):
            if area == 'euramet' and path.stem not in EURAMET_CG19_MODELS:
                continue
            p=read_project(path)
            document=p['document_info']['description_markdown']
            assert '操作して確認すること' not in document,path
            assert document.strip(),path
            assets=p.get('image_assets',{})
            assert assets,path
            references=set(re.findall(r'asset:([a-f0-9]{64})',json.dumps(p,ensure_ascii=False)))
            assert references and references<=set(assets),path
            count=0
            for name,info in p['variable_values'].items():
                if info['type']=='result':continue
                assert info.get('definition','').strip(),(path,name)
                for value in info['values']:
                    assert value.get('description','').strip(),(path,name)
                count+=1
            records.append(dict(project=path.relative_to(EXAMPLES), explained_inputs=count, images=len(assets)))
    assert len(records)==24
    print(f'Presentation checked: {len(records)} models, {sum(r["explained_inputs"] for r in records)} inputs, {sum(r["images"] for r in records)} embedded images.')


if __name__=='__main__':check()
