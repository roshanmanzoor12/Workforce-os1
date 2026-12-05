"""Stable occupation keys, independent of workspace authorization roles."""
CATALOG = {
    'Sales': ('Sales Executive','Sales Manager','Business Development Executive','Lead Generation Specialist','Account Executive','Telemarketer'),
    'Creative': ('Video Editor','Graphic Designer','Motion Graphics Designer','UI/UX Designer','Photographer','Animator'),
    'Marketing': ('Digital Marketing Executive','SEO Specialist','Social Media Manager','Media Buyer','PPC Specialist','Content Writer','Email Marketing Specialist','Marketing Manager'),
    'Technology': ('Frontend Developer','Backend Developer','Full Stack Developer','Software Engineer','QA Engineer','DevOps Engineer','IT Support Specialist','Data Analyst'),
    'Finance and Administration': ('Accountant','Bookkeeper','Finance Manager','HR Manager','Recruiter','Administrative Assistant','Data Entry Operator'),
    'Customer Service': ('Customer Support Executive','Customer Success Manager','Call Center Agent','Virtual Assistant'),
    'Management': ('Chief Executive Officer','Operations Manager','Project Manager','Team Leader','General Manager'),
    'Other': ('Other',),
}

def occupation_options():
    return [{'group': group, 'label': label, 'key': label.casefold().replace('/', '-').replace(' ', '-')} for group, labels in CATALOG.items() for label in labels]
