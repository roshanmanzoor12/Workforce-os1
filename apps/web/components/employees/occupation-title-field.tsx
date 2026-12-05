"use client";
import { useState } from "react";

const choices = ["Accountant", "Administrative Assistant", "Backend Developer", "Business Development Executive", "Content Writer", "Customer Support Executive", "Data Analyst", "Digital Marketing Executive", "Frontend Developer", "Graphic Designer", "HR Manager", "IT Support Specialist", "Media Buyer", "Operations Manager", "PPC Specialist", "Project Manager", "QA Engineer", "Recruiter", "Sales Executive", "SEO Specialist", "Social Media Manager", "Software Engineer", "UI/UX Designer", "Video Editor", "Virtual Assistant"];

export function OccupationTitleField({value, disabled, onChange}: {value: string; disabled?: boolean; onChange: (value: string) => void}) {
  const [custom, setCustom] = useState(false);
  const isOther = custom || (!!value && !choices.includes(value));
  return <div style={{display:"grid",gap:6}}>
    <label className="ec-field">Job title / occupation
      <select disabled={disabled} value={isOther ? "__other" : value} onChange={e => {const next=e.target.value; setCustom(next === "__other"); onChange(next === "__other" ? "" : next);}}>
        <option value="">Not specified</option>
        {choices.map(title => <option key={title} value={title}>{title}</option>)}
        <option value="__other">Other</option>
      </select>
    </label>
    {isOther && <label className="ec-field">Custom job title<input maxLength={150} disabled={disabled} value={value} onChange={e=>onChange(e.target.value)} /></label>}
    <small>Saved to the existing job title field. Does not change workspace access or monitoring policy.</small>
  </div>;
}
