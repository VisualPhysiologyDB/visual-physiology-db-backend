/* Scientific content and explicit public CSV contracts; no Django/database required. */
const assert = require('node:assert/strict');
const {exportRows, exportCSV, referenceFields, tuningEvidenceRows} = require('../static/core/vpod-data.js');
const reference = {refid: 42, doi: '10.1234/measurement', title: 'A title, with "quotes"\nand a newline',
    publication_date: '2020-04', year_of_publication: 2020, online_date: '2019-12-01', print_date: '2020-04',
    identifier_kind: 'doi', status: 'APPROVED', mom_raw: 'DO NOT EXPORT', notes: 'DO NOT EXPORT',
    raw_citation: 'Original duplicate citation', source_data: {secret: 'DO NOT EXPORT'},
    measurement_methods: [{name: 'MSP', kind: 'experimental', uncertain: true}, {name: 'Sequence model', kind: 'computational_inference', uncertain: false}]};
const sequenceRef = {refid: 7, doi: '10.1234/sequence', title: 'Sequence paper', year_of_publication: 1999};
const protein = {opsinid: 12, phylum: 'Chordata', genus: 'Example', species: 'species', gene_family: 'RH1',
    accession: 'ABC123_N83D', protein_sequence: 'MPEPTIDE\nSEQUENCE', dna_sequence: 'ATGC', reference: sequenceRef, status: 'APPROVED'};
const assay = {hetid: 123, opsin: protein, reference, lambda_max: 500, error: 0, mutations: 'N83D', cell_culture: 'HEK293T',
    is_inferred: false, inference_source: null, new_internal_field: 'DO NOT EXPORT'};
const projected = exportRows([assay], 'heterologous')[0];
assert.equal(projected.het_id, 123);
assert.equal(projected.opsin_id, 12);
for (const key of ['phylum','genus','species','gene_family','accession','protein_sequence','dna_sequence']) assert.equal(projected[key], protein[key]);
assert.equal(projected.mutations, 'N83D'); assert.equal(projected.cell_culture, 'HEK293T');
assert.equal(projected.lambda_max_nm, 500); assert.equal(projected.error_nm, 0);
assert.equal(projected.is_inferred, false); assert.equal(projected.inference_source, null);
assert.equal(projected.reference_id, 42); assert.equal(projected.doi, reference.doi);
assert.equal(projected.title, reference.title); assert.equal(projected.publication_date, '2020-04');
assert.equal(projected.sequence_reference_id, 7); assert.equal(projected.sequence_doi, sequenceRef.doi);
assert.equal(projected.sequence_publication_date, '1999');
assert.equal(projected.citation, null); // No redundant raw copy of an identified publication.
const inferred = exportRows([{...assay, is_inferred: true, inference_source: 'MNM | comp_db_id=1'}], 'heterologous')[0];
assert.equal(inferred.is_inferred, true); assert.equal(inferred.inference_source, 'MNM | comp_db_id=1');
const missing = exportRows([{hetid: 124, opsin: null, reference: null, lambda_max: null, error: null}], 'heterologous')[0];
assert.deepEqual(Object.keys(missing), Object.keys(projected));
assert.equal(missing.lambda_max_nm, null); assert.equal(missing.opsin_id, null); assert.equal(missing.doi, null);
assert.equal(missing.sequence_doi, null); // Never substitute the other source into a missing role.
assert.equal(referenceFields({publication_date:'2021'}).publication_date, '2021');
assert.equal(referenceFields({publication_date:'2021-02-03'}).publication_date, '2021-02-03');
assert.equal(referenceFields({year_of_publication:0}).publication_date, null);
assert.equal(referenceFields({raw_citation:'Unresolved citation supplied by author'}).citation, 'Unresolved citation supplied by author');
assert.equal(referenceFields({title:'Title only',raw_citation:'Author, journal, pages; DOI unresolved'}).citation, 'Author, journal, pages; DOI unresolved');
assert.equal(referenceFields({doi:'placeholder', source_url:'javascript:alert(1)'}).source_url, null);
assert.equal(referenceFields({source_url:'https://example.org/dataset'}).source_url, 'https://example.org/dataset');
const referenceRow = exportRows([reference], 'references')[0];
assert.equal(referenceRow.measurement_methods, 'MSP (uncertain); Sequence model [computational inference]');
const scp = exportRows([{scpid:8, lambda_max:520, error:0.5, chromophore:'A1', photoreceptor_type:'rod', cell_subtype:'single', notes:'Reported error type unspecified', reference}], 'scp')[0];
assert.equal(scp.error_nm, 0.5); assert.equal(scp.photoreceptor_type, 'rod'); assert.equal(scp.notes, 'Reported error type unspecified');
const acuity = exportRows([{acuid:5, genus:null, species:null, cpd:null, body_length_cm:1.25,
    interommatidial_angle_deg:2, acceptance_angle_deg:3, lens_diameter_mm:4, feller_ref_id:'F7', source_record_id:'009',
    source_data:{Species:'Taxon A or Taxon B', ignored_metadata:'DO NOT EXPORT'}, quality_flags:['ambiguous taxonomy'], reference}], 'visual-acuity')[0];
assert.equal(acuity.original_taxonomy, 'Taxon A or Taxon B'); assert.equal(acuity.cpd, null);
assert.equal(acuity.body_length_cm, 1.25); assert.equal(acuity.acceptance_angle_deg, 3); assert.equal(acuity.interommatidial_angle_deg, 2); assert.equal(acuity.lens_diameter_mm, 4);
assert.equal(acuity.feller_ref_id, 'F7'); assert.equal(acuity.source_record_id, '009'); assert.equal(acuity.quality_flags, 'ambiguous taxonomy');
const before = JSON.stringify(assay);
const csv = exportCSV([assay, {...assay, mutations:'=formula', is_inferred:true}], 'heterologous');
assert.equal(JSON.stringify(assay), before); // Export does not mutate the displayed/API data.
assert(csv.includes('"A title, with ""quotes""\nand a newline"'));
assert(csv.includes('"MPEPTIDE\nSEQUENCE"')); assert(csv.includes('"\'=formula"'));
assert(csv.includes('"false"')); assert(csv.includes('"true"')); assert(csv.includes('"0"'));
assert(!csv.includes('DO NOT EXPORT'));
for (const row of [projected, missing, scp, acuity, referenceRow, exportRows([protein],'opsins')[0]]) {
    assert(Object.keys(row).every(k => /^[a-z][a-z0-9_]*$/.test(k)));
    for (const k of ['status','source_data','identifier_kind','online_date','print_date','mom_raw']) assert(!(k in row));
}
assert.equal(exportCSV([], 'opsins'), '');
assert.throws(() => exportRows([assay], 'unrecognized'), /No public export schema/);
const evidence = {key:'test', category:'MEASURED', organism:'Example species', subtype:'RH1', protein_key:'bovine',
    original_notation:'N83D', changes:[{position:83,from:'N',to:'D'}], baseline_nm:500,mutant_nm:503,shift_nm:3,
    conditions:{approval:{mode:'AUTO'},secret:'DO NOT EXPORT'},
    references:[{...reference,role:'PRIMARY'},{...sequenceRef,role:'PRIMARY'}],
    assays:[{role:'WT',reference_id:42,hetid:1,lambda_max:500,culture:'WT culture',phylum:'Chordata'},
        {role:'Mutant',reference_id:7,hetid:2,lambda_max:503,culture:'Mutant culture',phylum:'Chordata'}]};
const [wt,mutant]=tuningEvidenceRows([evidence]);
assert.equal(wt.wt_lambda_max_nm,500); assert.equal(wt.mutant_lambda_max_nm,null);
assert.equal(mutant.mutant_lambda_max_nm,503); assert.equal(mutant.wt_lambda_max_nm,null);
assert.equal(wt.wt_het_id,1); assert.equal(mutant.mutant_het_id,2);
assert.equal(wt.wt_cell_culture,'WT culture'); assert.equal(mutant.mutant_cell_culture,'Mutant culture');
assert.equal(wt.comparison_shift_nm,3); assert.equal(wt.approval_mode,'AUTO');
assert(!JSON.stringify([wt,mutant]).includes('DO NOT EXPORT'));
const review=tuningEvidenceRows([{...evidence,baseline_nm:null,mutant_nm:null,assays:[],references:[{...reference,role:'REVIEW'}]}])[0];
assert.equal(review.wt_lambda_max_nm,null); assert.equal(review.wt_cell_culture,null);
console.log('Export checks passed: scientific fields, source roles, dates, nulls/zero/false, inference, taxonomy, CSV escaping and metadata exclusion.');
