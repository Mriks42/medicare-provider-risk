{#
  Shared cleaning for the 18 LEIE record-layout fields (full snapshots and monthly supplements).

  exclusion_id identifies one exclusion action: the person or business, date of birth, exclusion
  type and exclusion date. OIG sometimes lists the same action twice with a small address or
  category variation; those rows share an exclusion_id and are collapsed downstream. Address,
  NPI and categories are deliberately not part of the key, because OIG corrects them over time.
#}
{% macro leie_clean_columns() -%}
    {{ hash_key([
        clean_text('lastname'), clean_text('firstname'), clean_text('midname'),
        clean_text('busname'), "nullif(trim(dob), '')", "trim(excltype)", "trim(excldate)"
    ]) }}                                                       as exclusion_id,
    {{ clean_text('lastname') }}                                as last_name,
    {{ clean_text('firstname') }}                               as first_name,
    {{ clean_text('midname') }}                                 as middle_name,
    {{ clean_text('busname') }}                                 as business_name,
    {{ clean_text('lastname') }} is not null                    as is_individual,
    {{ clean_text('general') }}                                 as general_category,
    {{ clean_text('specialty') }}                               as specialty,
    {{ clean_text('upin') }}                                    as upin,
    case
        when trim(npi) is null or trim(npi) in ('', '0', '0000000000') then null
        else lpad(trim(npi), 10, '0')
    end                                                         as npi,
    {{ parse_yyyymmdd('dob') }}                                 as birth_date,
    {{ clean_text('address') }}                                 as address,
    {{ clean_text('city') }}                                    as city,
    {{ clean_text('state') }}                                   as state,
    {{ clean_text('zip') }}                                     as zip,
    trim(excltype)                                              as excl_type,
    {{ parse_yyyymmdd('excldate') }}                            as excl_date,
    {{ parse_yyyymmdd('reindate') }}                            as reinstatement_date,
    {{ parse_yyyymmdd('waiverdate') }}                          as waiver_date,
    {{ clean_text('wvrstate') }}                                as waiver_state
{%- endmacro %}
