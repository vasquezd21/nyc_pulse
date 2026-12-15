{#
  Astoria/LIC zone for a lat/lon pair. Shared by every zoned model so the cutoffs live in one place.
  missing_label: zone for NULL coordinates.
  outside_label: if set, points outside the Astoria box get this label instead of the Steinway fallback.
#}
{% macro assign_zone(lat, lon, missing_label='Unknown', outside_label=none) -%}
    case
        when {{ lat }} is null or {{ lon }} is null then '{{ missing_label }}'
        when {{ lat }} >= 40.772 and {{ lon }} <= -73.918 then 'Ditmars / Waterfront'
        when {{ lat }} >= 40.760 and {{ lon }} <= -73.912 then '30th Ave / Broadway'
        when {{ lat }} < 40.760 and {{ lon }} <= -73.925 then 'Queensboro / LIC'
        {%- if outside_label is not none %}
        when {{ lat }} between 40.750 and 40.785 and {{ lon }} between -73.940 and -73.900
            then 'Steinway / East Astoria'
        else '{{ outside_label }}'
        {%- else %}
        else 'Steinway / East Astoria'
        {%- endif %}
    end
{%- endmacro %}
