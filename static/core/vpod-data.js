/* Shared pure data functions, usable in browser and Node tests. */
(function(root) {
    const ACUITY_BOUNDS = [0, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, Infinity];
    function referenceHistogram(rows) {
        const years = rows.map(r => r.year_of_publication ?? (r.publication_date ? Number(r.publication_date.slice(0, 4)) : null))
            .filter(y => Number.isInteger(y) && y > 0 && y <= 9999);
        const labels = years.length ? Array.from({length: Math.max(...years) - Math.min(...years) + 1}, (_, i) => Math.min(...years) + i) : [];
        const counts = new Map(); years.forEach(y => counts.set(y, (counts.get(y) || 0) + 1));
        return {labels, counts: labels.map(y => counts.get(y) || 0), plotted: years.length, excluded: rows.length - years.length};
    }
    function acuityHistogram(rows) {
        const labels = ACUITY_BOUNDS.slice(0, -1).map((v, i) => i === ACUITY_BOUNDS.length - 2 ? `≥${v}` : `${v}–<${ACUITY_BOUNDS[i + 1]}`);
        const counts = labels.map(() => 0);
        let plotted = 0;
        for (const row of rows) {
            if (!Number.isFinite(row.cpd) || row.cpd <= 0) continue;
            const index = ACUITY_BOUNDS.findIndex((v, i) => i < counts.length && row.cpd >= v && row.cpd < ACUITY_BOUNDS[i + 1]);
            if (index >= 0) {counts[index]++; plotted++;}
        }
        return {labels, counts, plotted, excluded: rows.length - plotted};
    }
    function trimEmptyBins(histogram) {
        const first = histogram.counts.findIndex(count => count > 0);
        if (first < 0) return {...histogram, labels: [], counts: []};
        let last = histogram.counts.length - 1;
        while (histogram.counts[last] === 0) last--;
        return {...histogram, labels: histogram.labels.slice(first, last + 1), counts: histogram.counts.slice(first, last + 1)};
    }
    function safeLink(value) {
        if (!value || /[\s\u0000-\u001f]/.test(value)) return null;
        try {
            const u = new URL(value);
            return ['https:', 'http:'].includes(u.protocol) && !u.username && !u.password ? u.href : null;
        } catch (_) {return null;}
    }
    // Public downloads have an explicit schema; new API/audit fields never become columns automatically.
    function referenceFields(reference, prefix = '') {
        const r = reference || {};
        const year = Number.isInteger(r.year_of_publication) && r.year_of_publication > 0 ? String(r.year_of_publication) : null;
        const doiUrl = typeof r.doi === 'string' && /^10\.\d{4,9}\/\S+$/i.test(r.doi) ? `https://doi.org/${r.doi}` : null;
        const url = [r.link, r.source_url, doiUrl].map(safeLink).find(Boolean) || null;
        const fields = {reference_id: r.refid ?? null, doi: r.doi ?? null, title: r.title ?? null,
            publication_date: r.publication_date || year, source_url: url,
            citation: !r.doi ? r.raw_citation || null : null};
        return Object.fromEntries(Object.entries(fields).map(([key, value]) => [prefix + key, value]));
    }
    function methodText(methods) {
        return (methods || []).map(m => typeof m === 'string' ? m :
            `${m.name}${m.uncertain ? ' (uncertain)' : ''}${m.kind && m.kind !== 'experimental' ? ` [${m.kind.replaceAll('_', ' ')}]` : ''}`).join('; ');
    }
    function sequenceFields(protein) {
        const p = protein || {};
        return {opsin_id: p.opsinid ?? null, phylum: p.phylum ?? null, genus: p.genus ?? null, species: p.species ?? null,
            gene_family: p.gene_family ?? null, accession: p.accession ?? null,
            protein_sequence: p.protein_sequence ?? null, dna_sequence: p.dna_sequence ?? null};
    }
    function exportRows(rows, tab) {
        return rows.map(row => {
            switch (tab) {
            case 'opsins':
                return {...sequenceFields(row), ...referenceFields(row.reference)};
            case 'heterologous':
                return {het_id: row.hetid, ...sequenceFields(row.opsin), mutations: row.mutations ?? null,
                    lambda_max_nm: row.lambda_max, error_nm: row.error ?? null, cell_culture: row.cell_culture ?? null,
                    is_inferred: row.is_inferred ?? null, inference_source: row.inference_source ?? null,
                    ...referenceFields(row.reference), ...referenceFields(row.opsin?.reference, 'sequence_')};
            case 'scp':
                return {scp_id: row.scpid, phylum: row.phylum ?? null, genus: row.genus ?? null, species: row.species ?? null,
                    photoreceptor_type: row.photoreceptor_type ?? null, cell_subtype: row.cell_subtype ?? null,
                    chromophore: row.chromophore ?? null, lambda_max_nm: row.lambda_max, error_nm: row.error ?? null,
                    notes: row.notes ?? null, ...referenceFields(row.reference)};
            case 'visual-acuity': {
                const rawTaxonomy = [row.source_data?.Genus, row.source_data?.Species].filter(Boolean).join(' ').trim();
                const taxonomy = [row.genus, row.species].filter(Boolean).join(' ').trim();
                return {acuity_id: row.acuid, genus: row.genus ?? null, species: row.species ?? null,
                    original_taxonomy: rawTaxonomy !== taxonomy ? rawTaxonomy : null, eye_type: row.eye_type ?? null,
                    cpd: row.cpd, body_length_cm: row.body_length_cm ?? null,
                    interommatidial_angle_deg: row.interommatidial_angle_deg ?? null, acceptance_angle_deg: row.acceptance_angle_deg ?? null,
                    lens_diameter_mm: row.lens_diameter_mm ?? null, feller_ref_id: row.feller_ref_id ?? null,
                    source_dataset: row.source_dataset ?? null, source_record_id: row.source_record_id ?? null,
                    notes: row.notes ?? null, quality_flags: (row.quality_flags || []).join('; '), ...referenceFields(row.reference)};
            }
            case 'references':
                return {...referenceFields(row), measurement_methods: methodText(row.measurement_methods)};
            default:
                throw new Error(`No public export schema for ${tab}`);
            }
        });
    }
    function tuningEvidenceRows(evidence) {
        return evidence.flatMap(e => e.references.map(ref => {
            const assays = e.assays || [], sources = assays.filter(a => a.reference_id === ref.refid);
            const wt = sources.find(a => a.role === 'WT'), mutant = sources.find(a => a.role === 'Mutant');
            const singlePrimary = !assays.length && e.references.length === 1 && ref.role === 'PRIMARY';
            const conditions = e.conditions || {};
            const value = (assay, field, fallback = null) => assay ? assay[field] ?? null : singlePrimary ? fallback : null;
            return {evidence_key: e.key, evidence_category: e.category, source_species: e.organism,
                phylum: [...new Set(sources.map(a => a.phylum).filter(Boolean))].join('; ') || conditions.phylum || null,
                gene_family: e.subtype, mutations: e.original_notation, numbering_protein: e.protein_key,
                source_positions: e.changes.map(c => c.position).join('; '),
                source_changes: e.changes.map(c => `${c.from || ''}${c.position}${c.to || ''}`).join('; '),
                combination_size: e.changes.length,
                wt_lambda_max_nm: value(wt, 'lambda_max', e.baseline_nm), mutant_lambda_max_nm: value(mutant, 'lambda_max', e.mutant_nm),
                comparison_shift_nm: e.shift_nm, wt_het_id: wt?.hetid ?? null, mutant_het_id: mutant?.hetid ?? null,
                wt_cell_culture: value(wt, 'culture', conditions.cell_culture), mutant_cell_culture: value(mutant, 'culture', conditions.cell_culture),
                approval_mode: conditions.approval?.mode || null, reference_role: ref.role, ...referenceFields(ref)};
        }));
    }
    function csvCell(value) {
        let text = value === null || value === undefined ? '' : String(value);
        // Spreadsheet safety; full original strings remain available through JSON API.
        if (typeof value === 'string' && /^[\s]*[=+@-]/.test(text)) text = "'" + text;
        return '"' + text.replace(/"/g, '""') + '"';
    }
    function exportCSV(rows, tab) {
        if (!rows.length) return '';
        const selected = exportRows(rows, tab);
        const headers = Object.keys(selected[0]);
        return [headers.map(csvCell).join(','), ...selected.map(r => headers.map(h => csvCell(r[h])).join(','))].join('\r\n');
    }
    const api = {ACUITY_BOUNDS, referenceHistogram, acuityHistogram, trimEmptyBins, safeLink, referenceFields, exportRows, exportCSV, tuningEvidenceRows};
    if (typeof module !== 'undefined') module.exports = api;
    root.VpodData = api;
})(typeof window !== 'undefined' ? window : globalThis);
