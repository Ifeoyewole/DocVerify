"""Create a fictional one-page certificate for demonstration."""
import argparse
from pathlib import Path
import fitz

p=argparse.ArgumentParser()
p.add_argument('output', nargs='?', default='sample.pdf')
a=p.parse_args()
path=Path(a.output)
if path.exists():
    p.error('Output already exists')
with fitz.open() as doc:
    page=doc.new_page()
    page.insert_text((70,100),'DEMO INSTITUTION',fontsize=24)
    page.insert_text((70,155),'Sample Academic Certificate',fontsize=20)
    page.insert_text((70,210),'Student: Fictional Student',fontsize=14)
    page.insert_text((70,245),'Programme: Computer Science',fontsize=14)
    page.insert_text((70,280),'Classification: Second Class Upper',fontsize=14)
    page.insert_text((70,350),'Demonstration only - not an official academic document.',fontsize=10)
    doc.save(path)
print(path)
