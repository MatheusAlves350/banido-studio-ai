@{
    # Habilita analise estatica apenas para severidades Error e Warning.
    Severity     = @('Error', 'Warning')

    # Exclusoes minimas para instaladores interativos em portugues.
    # Nenhuma regra de seguranca ou integridade e desativada neste perfil.
    ExcludeRules = @(
        # Instaladores interativos imprimem progresso e cores diretamente no console do usuario.
        'PSAvoidUsingWriteHost'
        # Funcoes internas dos scripts usam nomes descritivos em portugues sem verbos aprovados em ingles.
        'PSUseApprovedVerbs'
    )
}
